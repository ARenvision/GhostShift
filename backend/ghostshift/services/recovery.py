"""Crash recovery on startup (task 12.7).

Requirements 11.10, 11.11, 11.12, 19.15. Every Run left in ``running`` by a crash is
verified in its own ``BEGIN IMMEDIATE`` transaction:

1. the stored Realization (rebuilt from package and interruption rows through
   ``completion.stored_timeline``) matches ``run.realization_hash``;
2. exactly 5,000 package rows exist;
3. the event count is right. Chosen method: re-simulate the stored Realization and
   require the stored events to be exactly the contiguous seq values 1..N, where N is
   the re-simulated event count.

Consistent Runs become ``paused`` at the last committed ``clock_ticks`` and
``event_cursor`` (left untouched) with ``recovery_epoch`` incremented. Others become
``failed`` with a ``failure_reason``. Resuming (``RunService.resume``) then continues
from the committed position, and completion recomputes totals from the stored rows.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from ghostshift.engine.config import (
    NORMAL_SCENARIO,
    DefectSpec,
    InterruptionSpec,
    Realization,
    ScenarioSpec,
)
from ghostshift.engine.simulate import Timeline, simulate
from ghostshift.persistence.db import unit_of_work
from ghostshift.persistence.repositories import RunRepo
from ghostshift.services import playback
from ghostshift.services.completion import stored_timeline

PACKAGE_TOTAL = 5000


def _realization_of(tl: Timeline) -> Realization:
    return Realization(
        defects=tuple(
            DefectSpec(p.package_id, p.category, p.duration_ticks)
            for p in tl.packages
            if p.affected
        ),
        interruptions=tuple(
            InterruptionSpec(i.event_id, i.checkpoint_package, i.kind, i.elapsed_ticks)
            for i in tl.interruptions
        ),
    )


def check_consistency(
    conn: sqlite3.Connection, run_id: str, spec: ScenarioSpec = NORMAL_SCENARIO
) -> str | None:
    """None when the Run's stored rows are consistent, else a failure reason."""
    packages = conn.execute(
        "SELECT COUNT(*) FROM package WHERE run_id = ?", (run_id,)
    ).fetchone()[0]
    if packages != PACKAGE_TOTAL:
        return f"package rows: expected {PACKAGE_TOTAL}, found {packages}"

    try:
        tl = stored_timeline(conn, run_id, spec)  # verifies the realization hash
    except Exception as exc:  # noqa: BLE001 - any unreadable state is a failed Run
        return f"realization check failed: {exc}"

    try:
        expected = len(simulate(spec, _realization_of(tl)).events)
    except Exception as exc:  # noqa: BLE001
        return f"re-simulation failed: {exc}"
    count, low, high = conn.execute(
        "SELECT COUNT(*), MIN(seq), MAX(seq) FROM run_event WHERE run_id = ?", (run_id,)
    ).fetchone()
    if count != expected or (count and (low != 1 or high != count)):
        return f"event rows: expected seq 1..{expected}, found {count} rows ({low}..{high})"
    return None


def recover_on_startup(
    conn: sqlite3.Connection, spec: ScenarioSpec = NORMAL_SCENARIO
) -> list[tuple[str, str]]:
    """Recover every ``running`` Run. Returns ``[(run_id, "paused" | "failed")]``."""
    playback.clear_cache()  # never trust timelines cached before the crash check
    outcomes: list[tuple[str, str]] = []
    for row in RunRepo(conn).list("running"):
        run_id = row["id"]
        with unit_of_work(conn, write=True):
            runs = RunRepo(conn)
            run = runs.get(run_id)
            if run is None or run["state"] != "running":
                continue  # changed since listing
            sample_id = (run["sample_id"] or 0) + 1
            reason = check_consistency(conn, run_id, spec)
            if reason is None:
                runs.set_state(
                    run_id,
                    "paused",
                    recovery_epoch=(run["recovery_epoch"] or 0) + 1,
                    sample_id=sample_id,
                )
                outcomes.append((run_id, "paused"))
            else:
                runs.set_state(
                    run_id,
                    "failed",
                    failure_reason=reason,
                    ended_at=datetime.now(timezone.utc).isoformat(),
                    sample_id=sample_id,
                )
                outcomes.append((run_id, "failed"))
    playback.clear_cache()
    return outcomes
