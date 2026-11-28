"""What-if staffing and replay (task 12.8).

Requirements 5.4, 9.7, 9.12, 24.1, 24.2, 24.3, 24.5, 24.6. Both services recompute
from the stored Realization (rebuilt from stored rows and checked against the Run's
``realization_hash``). They never draw random numbers: a tripwire makes any draw
raise. Results go only to ``whatif_result`` and are labeled as not part of
production history. The Run summary, Plan and archived forecasts are untouched.

Replay-from-seed is the one documented exception: it draws from the stored
Root_Seed on purpose, outside the tripwire, as a separate check.
"""

from __future__ import annotations

import contextlib
import json
import random
import secrets
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any, Iterator

import numpy as np

from ghostshift.engine.config import NORMAL_SCENARIO, Realization, ScenarioSpec
from ghostshift.engine.metrics import metrics
from ghostshift.engine.realization import draw_realization, realization_hash
from ghostshift.engine.simulate import Timeline, simulate
from ghostshift.persistence.db import unit_of_work
from ghostshift.persistence.repositories import RunRepo
from ghostshift.persistence.repositories.analysis import AnalysisRepo
from ghostshift.persistence.repositories.summary import SummaryRepo
from ghostshift.services.completion import build_summary_row, stored_timeline
from ghostshift.services.runs import RunError, RunNotFound

NOT_PRODUCTION_LABEL = "not part of production history"

_SUMMARY_IGNORED = ("created_at",)


class RandomnessForbidden(AssertionError):
    """A random draw happened inside a protected what-if or replay block."""


def _forbidden(name: str):
    def raiser(*_args: Any, **_kwargs: Any) -> Any:
        raise RandomnessForbidden(f"random call not allowed during what-if or replay: {name}")

    raiser.__name__ = name
    return raiser


_NUMPY_MODULE_NAMES = (
    "default_rng", "Generator", "RandomState", "random", "rand", "randn", "randint",
    "random_sample", "random_integers", "choice", "shuffle", "permutation", "bytes",
    "normal", "uniform", "standard_normal", "seed", "sample", "ranf",
)
_SECRETS_NAMES = (
    "token_bytes", "token_hex", "token_urlsafe", "randbelow", "randbits", "choice",
    "SystemRandom",
)


@contextlib.contextmanager
def random_tripwire() -> Iterator[None]:
    """Make every numpy.random, random and secrets draw raise inside the block."""
    saved: list[tuple[Any, str, Any]] = []

    def patch(obj: Any, name: str) -> None:
        if not hasattr(obj, name):
            return
        original = getattr(obj, name)
        try:
            setattr(obj, name, _forbidden(f"{getattr(obj, '__name__', obj)}.{name}"))
        except (TypeError, AttributeError):
            return  # immutable extension type; the module-level names are patched instead
        saved.append((obj, name, original))

    try:
        for name in _NUMPY_MODULE_NAMES:
            patch(np.random, name)
        # Generator methods (works when the type allows it; otherwise the
        # constructors above are already blocked).
        generator = saved_generator = getattr(np.random, "Generator", None)
        for saved_obj, saved_name, original in saved:
            if saved_obj is np.random and saved_name == "Generator":
                generator = original
        if generator is not None:
            for name in dir(generator):
                if not name.startswith("_"):
                    patch(generator, name)
        del saved_generator
        for name in getattr(random, "__all__", ()):
            patch(random, name)
        for name in _SECRETS_NAMES:
            patch(secrets, name)
        yield
    finally:
        for obj, name, original in reversed(saved):
            setattr(obj, name, original)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _realization_of(tl: Timeline) -> Realization:
    from ghostshift.engine.config import DefectSpec, InterruptionSpec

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


def _require_stored_run(conn: sqlite3.Connection, run_id: str) -> tuple[sqlite3.Row, sqlite3.Row]:
    run = RunRepo(conn).get(run_id)
    if run is None:
        raise RunNotFound(run_id)
    summary = SummaryRepo(conn).get(run_id)
    if run["state"] != "completed" or summary is None:
        raise RunError("RUN_NOT_COMPLETED", run_id)
    return run, summary


def _store(
    conn: sqlite3.Connection,
    run_id: str,
    kind: str,
    workers: int | None,
    matches: int | None,
    result: dict[str, Any],
) -> str:
    result = {"label": NOT_PRODUCTION_LABEL, "kind": kind, **result}
    result_id = uuid.uuid4().hex
    created = _now()
    with unit_of_work(conn, write=True):
        AnalysisRepo(conn).insert_whatif_result(
            {
                "id": result_id,
                "run_id": run_id,
                "kind": kind,
                "workers": workers,
                "matches_original": matches,
                "result_json": json.dumps(result, sort_keys=True),
                "created_at": created,
            }
        )
    return result_id


class StaffingService:
    def __init__(self, conn: sqlite3.Connection, spec: ScenarioSpec = NORMAL_SCENARIO) -> None:
        self.conn = conn
        self.spec = spec

    def what_if(self, run_id: str, workers: int) -> dict[str, Any]:
        """Re-simulate the stored realization with ``workers`` correction workers."""
        if isinstance(workers, bool) or not isinstance(workers, int) or workers < 1:
            raise RunError("INVALID_WORKERS", str(workers))
        _require_stored_run(self.conn, run_id)
        spec = ScenarioSpec(
            package_count=self.spec.package_count,
            line_interval_ticks=self.spec.line_interval_ticks,
            line_operators=self.spec.line_operators,
            correction_workers=workers,
            shift_ticks=self.spec.shift_ticks,
            slowdown_speed=self.spec.slowdown_speed,
        )
        with random_tripwire():
            stored = stored_timeline(self.conn, run_id, self.spec)
            tl = simulate(spec, _realization_of(stored), workers)
            m = metrics(tl, spec)
            result = {
                "run_id": run_id,
                "workers": workers,
                "t_line_ticks": tl.t_line,
                "t_finish_ticks": tl.t_finish,
                "metrics": m.to_json(),
            }
        result_id = _store(self.conn, run_id, "what_if", workers, None, result)
        return {"id": result_id, **result, "label": NOT_PRODUCTION_LABEL}


class ReplayService:
    def __init__(self, conn: sqlite3.Connection, spec: ScenarioSpec = NORMAL_SCENARIO) -> None:
        self.conn = conn
        self.spec = spec

    def _events_of(self, run_id: str) -> list[tuple]:
        rows = self.conn.execute(
            "SELECT seq, time_ticks, phase, kind, package_id, worker_id, interruption_event_id "
            "FROM run_event WHERE run_id = ? ORDER BY seq",
            (run_id,),
        ).fetchall()
        return [tuple(r) for r in rows]

    def replay(self, run_id: str) -> dict[str, Any]:
        """Rebuild from stored rows, re-simulate, and compare with the stored results."""
        run, summary = _require_stored_run(self.conn, run_id)
        stored_events = self._events_of(run_id)
        with random_tripwire():
            stored = stored_timeline(self.conn, run_id, self.spec)
            real = _realization_of(stored)
            tl = simulate(self.spec, real)
            fresh = build_summary_row(run_id, tl, self.spec, "")
            summary_diffs = sorted(
                k
                for k, v in fresh.items()
                if k not in _SUMMARY_IGNORED and summary[k] != v
            )
            events_match = tl.events == stored.events and len(stored_events) == len(tl.events)
            rebuilt_hash = realization_hash(real)
        hash_match = rebuilt_hash == run["realization_hash"]

        # Replay-from-seed: the documented exception, outside the tripwire.
        seed_hash = realization_hash(draw_realization(int(run["root_seed"])))
        seed_match = seed_hash == run["realization_hash"]

        matches = not summary_diffs and events_match and hash_match and seed_match
        result = {
            "run_id": run_id,
            "summary_matches": not summary_diffs,
            "summary_differences": summary_diffs,
            "event_log_matches": events_match,
            "event_count": len(stored_events),
            "realization_hash_matches": hash_match,
            "seed_replay_matches_hash": seed_match,
        }
        result_id = _store(self.conn, run_id, "replay", None, 1 if matches else 0, result)
        return {
            "id": result_id,
            "matches_original": matches,
            **result,
            "label": NOT_PRODUCTION_LABEL,
        }
