"""RunClock: one asyncio task for the Active_Run (task 12.5, DDR-9, DDR-13).

Requirements 10.8, 11.16, 11.17, 17.5, 17.9, 17.11, 25.9, 27.1. The clock advances
simulated ticks by elapsed wall time x TICKS_PER_SECOND x speed (capped at T_finish),
commits ``clock_ticks``, ``event_cursor`` and ``sample_id`` as one sample in one
transaction, and notifies subscribers only after that commit.
"""

from __future__ import annotations

import asyncio
import math
import sqlite3
import time
from fractions import Fraction
from typing import Any, Callable

from ghostshift.engine.units import TICKS_PER_SECOND
from ghostshift.persistence.db import unit_of_work
from ghostshift.persistence.repositories import RunRepo
from ghostshift.services.playback import cursor_for_tick, load_timeline

# Speed s = s simulated seconds per wall-second (DDR-17). 500 is the Demo preset. A superset of
# the earlier (1, 2, 4, 8, 16), so stored speeds and existing requests stay valid.
SPEEDS = (1, 2, 4, 8, 16, 60, 120, 250, 500)
DEMO_SPEED = 500
# DDR-9 (Clarification 21): four committed samples per wall-second.
SAMPLE_INTERVAL_SECONDS = 0.25

Subscriber = Callable[[dict[str, Any]], None]


class RunClock:
    def __init__(
        self,
        conn: sqlite3.Connection,
        time_source: Callable[[], float] = time.monotonic,
        interval: float = SAMPLE_INTERVAL_SECONDS,
        on_finish_reached: Callable[[str], None] | None = None,
    ) -> None:
        self.conn = conn
        self.time_source = time_source
        self.interval = interval
        # Called once, from the clock task, after the committed sample reaches T_finish (T3 follows).
        self.on_finish_reached = on_finish_reached
        self._reached_finish = False
        self.run_id: str | None = None
        self.speed = SPEEDS[0]
        self._last = Fraction(0)
        self._pending = Fraction(0)
        self._task: asyncio.Task[None] | None = None
        self._subscribers: list[Subscriber] = []

    def subscribe(self, callback: Subscriber) -> None:
        self._subscribers.append(callback)

    def unsubscribe(self, callback: Subscriber) -> None:
        if callback in self._subscribers:
            self._subscribers.remove(callback)

    def subscribe_queue(self) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._subscribers.append(queue.put_nowait)
        return queue

    def start(self, run_id: str, *, run_task: bool = True) -> None:
        """Attach to a run and, inside an event loop, start the single clock task."""
        if self._task is not None and not self._task.done():
            raise RuntimeError("a RunClock task is already running")
        run = RunRepo(self.conn).get(run_id)
        if run is None:
            raise ValueError(run_id)
        self.run_id = run_id
        self.speed = run["playback_speed"] or SPEEDS[0]
        self._pending = Fraction(0)
        self._last = Fraction(self.time_source())
        if run_task:
            self._task = asyncio.get_running_loop().create_task(self._loop())

    def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            self._task = None

    def set_speed(self, speed: int, now: float | None = None) -> None:
        """Change only the presentation rate; elapsed time so far keeps the old rate."""
        if speed not in SPEEDS:
            raise ValueError(f"speed must be one of {SPEEDS}")
        self._accrue(self.time_source() if now is None else now)
        self.speed = speed
        if self.run_id is not None:
            with unit_of_work(self.conn, write=True):
                RunRepo(self.conn).set_playback_speed(self.run_id, speed)

    def _accrue(self, now: float) -> None:
        moment = Fraction(now)
        self._pending += (moment - self._last) * TICKS_PER_SECOND * self.speed
        self._last = moment

    async def _loop(self) -> None:
        while True:
            await asyncio.sleep(self.interval)
            sample = self.tick_once(self.time_source())
            if sample is not None and self._reached_finish and self.on_finish_reached is not None:
                run_id = sample["run_id"]
                self._task = None  # this task ends here; stop() must not cancel the completion
                self.on_finish_reached(run_id)
                return

    def tick_once(self, now: float) -> dict[str, Any] | None:
        """Advance to ``now``, commit one sample, then notify. None if not running."""
        if self.run_id is None:
            return None
        self._accrue(now)
        sample = self._commit()
        if sample is not None:
            for callback in list(self._subscribers):
                callback(sample)
        return sample

    def _commit(self) -> dict[str, Any] | None:
        run_id = self.run_id
        assert run_id is not None
        with unit_of_work(self.conn, write=True):
            repo = RunRepo(self.conn)
            run = repo.get(run_id)
            if run is None or run["state"] != "running":
                self._pending = Fraction(0)
                return None
            tl = load_timeline(self.conn, run_id)
            whole = math.floor(self._pending)
            self._pending -= whole
            ticks = min((run["clock_ticks"] or 0) + whole, tl.t_finish)
            if ticks == tl.t_finish:
                self._pending = Fraction(0)
            self._reached_finish = ticks == tl.t_finish
            cursor = cursor_for_tick(tl, ticks)
            sample_id = (run["sample_id"] or 0) + 1
            repo.update_clock(run_id, ticks, cursor, sample_id)
            sample = {
                "run_id": run_id,
                "epoch": run["recovery_epoch"],
                "sample_id": sample_id,
                "clock_ticks": ticks,
                "event_cursor": cursor,
                "state": run["state"],
                "speed": self.speed,
            }
        return sample
