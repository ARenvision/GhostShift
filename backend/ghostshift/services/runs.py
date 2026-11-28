"""Run start (T2) with the atomic stale check (task 12.3).

Requirements 10.7, 10.11-10.15, 11.4, 11.13, 5.2, 28.2. Everything happens in one
``BEGIN IMMEDIATE`` transaction: the rejection checks first, then the Realization
draw, simulation, row inserts, ``frozen_seq``, and the planned -> running move.
A rejected or failed start creates no rows.
"""

from __future__ import annotations

import json
import secrets
import sqlite3
from datetime import datetime, timezone
from typing import Callable

from ghostshift.engine.config import NORMAL_SCENARIO, ScenarioSpec
from ghostshift.engine.realization import draw_realization, realization_hash, rng_details
from ghostshift.engine.simulate import simulate
from ghostshift.persistence.comparable import build_comparable_key
from ghostshift.persistence.db import next_seq, unit_of_work
from ghostshift.persistence.repositories import HistoryRepo, PlanRepo, RunRepo, TimelineRepo
from ghostshift.persistence.timeline_mapping import (
    event_rows,
    interruption_rows,
    package_rows,
)

ROOT_SEED_BITS = 128


class RunError(Exception):
    """A Run request that cannot be satisfied. ``code`` is a stable identifier."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(f"{code}: {message}" if message else code)
        self.code = code


class RunNotFound(RunError):
    def __init__(self, run_id: str) -> None:
        super().__init__("RUN_NOT_FOUND", run_id)


class AlreadyStarted(RunError):
    def __init__(self, state: str) -> None:
        super().__init__("ALREADY_STARTED", state)


class IllegalTransition(RunError):
    def __init__(self, state: str) -> None:
        super().__init__("ILLEGAL_TRANSITION", state)


class ActiveRunExists(RunError):
    def __init__(self, active_run_id: str) -> None:
        super().__init__("ACTIVE_RUN_EXISTS", active_run_id)
        self.active_run_id = active_run_id


class StaleForecast(RunError):
    def __init__(self, plan_id: str) -> None:
        super().__init__("STALE_FORECAST", plan_id)


def default_seed_source() -> int:
    return secrets.randbits(ROOT_SEED_BITS)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class RunService:
    def __init__(
        self,
        conn: sqlite3.Connection,
        spec: ScenarioSpec = NORMAL_SCENARIO,
        seed_source: Callable[[], int] = default_seed_source,
    ) -> None:
        if spec != NORMAL_SCENARIO:
            raise ValueError("only the normal scenario is supported")
        self.conn = conn
        self.spec = spec
        self.seed_source = seed_source

    def start(self, run_id: str) -> dict[str, object]:
        """T2. Returns ``{"run_id", "root_seed", "realization_hash", "frozen_seq"}``."""
        # Imported here so a signature change in plans.py cannot break import of this module.
        from ghostshift.services.plans import config_fingerprint, forecast_fingerprint

        now = _now()
        with unit_of_work(self.conn, write=True):
            runs, plans = RunRepo(self.conn), PlanRepo(self.conn)
            run = runs.get(run_id)
            if run is None:
                raise RunNotFound(run_id)

            # 1. rejections, before any row is written
            state = run["state"]
            if state in ("running", "paused", "completed"):
                raise AlreadyStarted(state)
            if state in ("cancelled", "failed"):
                raise IllegalTransition(state)
            active = runs.get_active()
            if active is not None:
                raise ActiveRunExists(active["id"])

            plan = plans.get(run["plan_id"])
            engine_version = run["engine_version"]
            history = HistoryRepo(self.conn).comparable_history(
                build_comparable_key(self.spec, engine_version), plan["window_length"]
            )
            current = forecast_fingerprint(
                config_fingerprint(self.spec, engine_version),
                plan["window_length"],
                history.run_ids,
            )
            if current != plan["forecast_fingerprint"]:
                raise StaleForecast(plan["id"])

            # 2. fresh Root_Seed, Realization, simulation
            seed = int(self.seed_source())
            if not 0 <= seed < (1 << ROOT_SEED_BITS):
                raise ValueError("root seed must be a 128-bit unsigned integer")
            realization = draw_realization(seed)
            timeline = simulate(self.spec, realization)
            digest = realization_hash(realization)

            # 3. persist and transition
            timeline_repo = TimelineRepo(self.conn)
            timeline_repo.insert_packages(package_rows(run_id, timeline.packages))
            timeline_repo.insert_interruptions(
                interruption_rows(run_id, timeline.interruptions)
            )
            timeline_repo.insert_events(event_rows(run_id, timeline.events))
            frozen_seq = next_seq(self.conn)
            plans.set_frozen_seq(plan["id"], frozen_seq)
            runs.set_state(
                run_id,
                "running",
                root_seed=str(seed),
                rng_details_json=json.dumps(rng_details(), sort_keys=True),
                realization_hash=digest,
                started_seq=next_seq(self.conn),
                started_at=now,
            )
        return {
            "run_id": run_id,
            "root_seed": str(seed),
            "realization_hash": digest,
            "frozen_seq": frozen_seq,
        }

    # -- pause / resume / cancel (task 12.4; Requirements 11.2, 11.3, 11.5-11.9, 17.12) --

    def _transition(
        self, run_id: str, allowed_from: tuple[str, ...], target: str, **extra: object
    ) -> dict[str, object]:
        """One BEGIN IMMEDIATE transaction moving a Run to ``target``.

        A disallowed source state raises ILLEGAL_TRANSITION with nothing written. The
        schema trigger is the backstop and its abort maps to the same typed error.
        """
        with unit_of_work(self.conn, write=True):
            runs = RunRepo(self.conn)
            run = runs.get(run_id)
            if run is None:
                raise RunNotFound(run_id)
            state = run["state"]
            if state not in allowed_from:
                raise IllegalTransition(state)
            values = dict(extra)
            for key in ("clock_ticks", "event_cursor"):
                if key in values and values[key] is None:
                    del values[key]
            values["sample_id"] = (run["sample_id"] or 0) + 1
            try:
                runs.set_state(run_id, target, **values)
            except sqlite3.IntegrityError as exc:
                if "ILLEGAL_TRANSITION" in str(exc):
                    raise IllegalTransition(state) from exc
                raise
        updated = RunRepo(self.conn).get(run_id)
        return {
            "run_id": run_id,
            "state": updated["state"],
            "clock_ticks": updated["clock_ticks"],
            "event_cursor": updated["event_cursor"],
            "sample_id": updated["sample_id"],
        }

    def pause(
        self,
        run_id: str,
        clock_ticks: int | None = None,
        event_cursor: int | None = None,
    ) -> dict[str, object]:
        """running -> paused, storing the clock position when given."""
        return self._transition(
            run_id, ("running",), "paused", clock_ticks=clock_ticks, event_cursor=event_cursor
        )

    def resume(self, run_id: str) -> dict[str, object]:
        """paused -> running, from the stored (or recovered) clock position."""
        return self._transition(run_id, ("paused",), "running")

    def complete(self, run_id: str) -> sqlite3.Row:
        """T3 (task 12.6): running -> completed with summary and staffing analysis."""
        from ghostshift.services.completion import complete_run

        return complete_run(self.conn, run_id, self.spec)

    def finish(self, run_id: str) -> sqlite3.Row:
        """Immediate finish: commit T_finish and the final cursor, then complete."""
        from ghostshift.services.completion import complete_run

        return complete_run(self.conn, run_id, self.spec, finish=True)

    def cancel(self, run_id: str) -> dict[str, object]:
        """planned, running or paused -> cancelled in one transaction.

        A planned run has no Realization or timeline rows. For running and paused
        runs, the Realization, Timeline rows and last committed clock position are
        untouched; leaving running or paused frees the Active_Run slot.
        """
        return self._transition(
            run_id, ("planned", "running", "paused"), "cancelled", ended_at=_now()
        )
