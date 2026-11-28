"""Property 11: What-if and replay reuse the original realization.

Validates: Requirements 5.4, 24.1, 20.11.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import numpy as np
from hypothesis import given, settings
from hypothesis import strategies as st

from ghostshift.engine.config import NORMAL_SCENARIO, ScenarioSpec
from ghostshift.engine.metrics import metrics
from ghostshift.engine.simulate import simulate
from ghostshift.persistence.db import connect
from ghostshift.services import analysis as analysis_module
from ghostshift.services.analysis import ReplayService, StaffingService
from ghostshift.services.completion import stored_timeline
from ghostshift.services.plans import (
    OUTCOMES,
    ForecastPair,
    ForecastRecord,
    ForecastValue,
    PlanService,
)
from ghostshift.services.runs import RunService

STABLE_TABLES = ("package", "interruption", "run_event", "run_summary")


class StubProvider:
    def forecast(self, history, window_length, spec):
        values = tuple(
            ForecastValue(o, 1.0, 2.0, "count" if o == "defect_count" else "minutes")
            for o in OUTCOMES
        )
        return ForecastPair(
            neural=ForecastRecord("neural", "unavailable", "insufficient_history"),
            baseline=ForecastRecord("baseline", "available", values=values),
        )


def _snapshot(conn) -> dict[str, list[tuple]]:
    return {
        t: [tuple(r) for r in conn.execute(f"SELECT * FROM {t} ORDER BY 1, 2").fetchall()]
        for t in STABLE_TABLES
    }


def _run_identity(conn, run_id: str) -> tuple:
    r = conn.execute(
        "SELECT root_seed, realization_hash FROM run WHERE id=?", (run_id,)
    ).fetchone()
    return (r["root_seed"], r["realization_hash"])


def _stored_rows(conn, run_id: str):
    defects = [
        tuple(r)
        for r in conn.execute(
            "SELECT package_id, category, duration_ticks FROM package "
            "WHERE run_id=? AND category IS NOT NULL ORDER BY package_id",
            (run_id,),
        )
    ]
    interruptions = [
        tuple(r)
        for r in conn.execute(
            "SELECT event_id, checkpoint_package, kind, duration_ticks FROM interruption "
            "WHERE run_id=? ORDER BY event_id",
            (run_id,),
        )
    ]
    return defects, interruptions


def _check(seed: int, workers: int) -> None:
    calls = {"integers": 0}
    captured: list = []
    original_integers = np.random.Generator.integers
    original_simulate = analysis_module.simulate

    def spy_simulate(spec, realization, *args, **kwargs):
        captured.append(realization)
        return original_simulate(spec, realization, *args, **kwargs)

    with tempfile.TemporaryDirectory() as tmp:
        conn = connect(Path(tmp) / "prop11.sqlite3")
        try:
            ids = PlanService(conn, StubProvider()).create_plan(5, "baseline")
            run_id = ids["run_id"]
            svc = RunService(conn, seed_source=lambda: seed)
            svc.start(run_id)
            svc.complete(run_id)

            before = _snapshot(conn)
            identity_before = _run_identity(conn, run_id)
            defects, interruptions = _stored_rows(conn, run_id)

            # Expected result: engine on the realization rebuilt from stored rows.
            stored = stored_timeline(conn, run_id, NORMAL_SCENARIO)
            real = analysis_module._realization_of(stored)
            what_if_spec = ScenarioSpec(
                package_count=NORMAL_SCENARIO.package_count,
                line_interval_ticks=NORMAL_SCENARIO.line_interval_ticks,
                line_operators=NORMAL_SCENARIO.line_operators,
                correction_workers=workers,
                shift_ticks=NORMAL_SCENARIO.shift_ticks,
                slowdown_speed=NORMAL_SCENARIO.slowdown_speed,
            )
            expected_tl = simulate(NORMAL_SCENARIO, real, workers)
            expected_m = metrics(expected_tl, what_if_spec)

            # The real draw path must be unused inside what_if; count Generator.integers.
            def counting_integers(self, *a, **k):
                calls["integers"] += 1
                return original_integers(self, *a, **k)

            analysis_module.simulate = spy_simulate
            try:
                # Spy replaces the method only if the type allows it; the service
                # tripwire is the authoritative guard either way.
                patched = False
                try:
                    np.random.Generator.integers = counting_integers
                    patched = True
                except (TypeError, AttributeError):
                    pass
                try:
                    out = StaffingService(conn).what_if(run_id, workers)
                finally:
                    if patched:
                        np.random.Generator.integers = original_integers
                replay = ReplayService(conn).replay(run_id)
            finally:
                analysis_module.simulate = original_simulate

            assert calls["integers"] == 0

            assert out["t_finish_ticks"] == expected_tl.t_finish == expected_m.t_finish
            assert out["t_line_ticks"] == expected_tl.t_line
            assert out["metrics"]["correction_load_ticks"] == expected_tl.correction_load

            # Identical realization handed to the engine by what_if (and replay).
            assert len(captured) == 2
            for r in captured:
                assert [(d.package_id, d.category, d.duration_ticks) for d in r.defects] == defects
                assert [
                    (i.event_id, i.checkpoint_package, i.kind, i.duration_ticks)
                    for i in r.interruptions
                ] == interruptions

            row = conn.execute("SELECT * FROM whatif_result WHERE kind='replay'").fetchone()
            assert row["matches_original"] == 1
            assert replay["matches_original"] is True

            assert _snapshot(conn) == before
            assert _run_identity(conn, run_id) == identity_before
        finally:
            analysis_module.simulate = original_simulate
            conn.close()


# Feature: ghostshift-production-intelligence, Property 11: What-if and replay reuse the original realization
@settings(max_examples=10, deadline=None, database=None)
@given(seed=st.integers(min_value=0, max_value=2**64 - 1), workers=st.integers(1, 4))
def test_whatif_replay_reuse_realization_property(seed, workers) -> None:
    _check(seed, workers)
