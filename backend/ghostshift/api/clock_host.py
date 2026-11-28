"""Owns the single RunClock of the app (Requirements 11.4, 17.5, 17.6).

Created in the lifespan, which runs on the event loop thread. Lifecycle handlers are
``async`` so they run on that same thread and may use the clock's connection.
"""

from __future__ import annotations

import logging
import sqlite3

from ghostshift.persistence.repositories import RunRepo
from ghostshift.services.clock import RunClock
from ghostshift.services.runs import RunService

logger = logging.getLogger(__name__)


class ClockHost:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        self.clock = RunClock(conn, on_finish_reached=self._complete)

    def _complete(self, run_id: str) -> None:
        """T3 when playback reaches T_finish: the same completion as immediate finish (DDR-17)."""
        try:
            RunService(self.conn).complete(run_id)
        except Exception:
            # A concurrent /finish may already have completed the Run; the Run row stays authoritative.
            logger.exception("completion at T_finish failed for run %s", run_id)
        # Wake open streams so they read the completed row now instead of at the next poll.
        for callback in list(self.clock._subscribers):
            callback({"run_id": run_id, "state": "completed"})

    def attach_active(self) -> None:
        """Start ticking for a Run that is already ``running`` (e.g. after start/resume)."""
        run = RunRepo(self.conn).get_active()
        if run is not None and run["state"] == "running":
            self.clock.stop()
            self.clock.start(run["id"])

    def detach(self) -> None:
        self.clock.stop()

    def set_speed(self, run_id: str, speed: int) -> bool:
        """Apply speed through the clock when it drives this Run. False otherwise."""
        if self.clock.run_id == run_id and self.clock._task is not None:
            self.clock.set_speed(speed)
            return True
        return False

    def close(self) -> None:
        self.clock.stop()
        self.conn.close()
