"""Property 5: Replay determinism (task 12.17).

Validates: Requirements 5.3, 24.1, 20.10
"""

# Feature: ghostshift-production-intelligence, Property 5: Replay determinism

from __future__ import annotations

import tempfile
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from ghostshift.engine.config import NORMAL_SCENARIO
from ghostshift.engine.metrics import metrics
from ghostshift.engine.realization import draw_realization, realization_hash
from ghostshift.engine.simulate import simulate
from ghostshift.persistence.db import connect
from ghostshift.persistence.timeline_mapping import event_rows
from ghostshift.services.analysis import ReplayService, _realization_of, random_tripwire
from ghostshift.services.completion import build_summary_row, stored_timeline
from ghostshift.services.plans import (
    OUTCOMES,
    ForecastPair,
    ForecastRecord,
    ForecastValue,
    PlanService,
)
from ghostshift.services.runs import RunService

SEEDS = st.integers(min_value=0, max_value=2**128 - 1)

_EVENT_COLUMNS = (
    "run_id, seq, time_ticks, phase, kind, package_id, worker_id, "
    "interruption_event_id, payload_json"
)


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


@settings(max_examples=30, deadline=None, database=None)
@given(seed=SEEDS)
def test_same_seed_gives_identical_realization_timeline_and_metrics(seed: int) -> None:
    """**Validates: Requirements 5.3, 24.1**"""
    first = draw_realization(seed)
    second = draw_realization(seed)
    assert first == second
    assert realization_hash(first) == realization_hash(second)

    tl1 = simulate(NORMAL_SCENARIO, first)
    tl2 = simulate(NORMAL_SCENARIO, second)
    assert tl1 == tl2
    assert tl1.events == tl2.events

    m1 = metrics(tl1, NORMAL_SCENARIO)
    m2 = metrics(tl2, NORMAL_SCENARIO)
    assert m1.to_json() == m2.to_json()


@settings(max_examples=8, deadline=None, database=None)
@given(seed=SEEDS)
def test_stored_realization_replays_summary_and_events_without_randomness(seed: int) -> None:
    """**Validates: Requirements 5.3, 24.1, 20.10**"""
    with tempfile.TemporaryDirectory() as tmp:
        conn = connect(Path(tmp) / "replay.sqlite3")
        try:
            ids = PlanService(conn, StubProvider()).create_plan(5, "baseline")
            run_id = ids["run_id"]
            svc = RunService(conn, seed_source=lambda: seed)
            svc.start(run_id)
            svc.complete(run_id)

            stored_summary = dict(
                conn.execute("SELECT * FROM run_summary WHERE run_id=?", (run_id,)).fetchone()
            )
            stored_events = [
                dict(r)
                for r in conn.execute(
                    f"SELECT {_EVENT_COLUMNS} FROM run_event WHERE run_id=? ORDER BY seq",
                    (run_id,),
                ).fetchall()
            ]

            with random_tripwire():
                stored = stored_timeline(conn, run_id, NORMAL_SCENARIO)
                resimulated = simulate(NORMAL_SCENARIO, _realization_of(stored))
                summary_from_stored = build_summary_row(
                    run_id, stored, NORMAL_SCENARIO, stored_summary["created_at"]
                )
                summary_from_replay = build_summary_row(
                    run_id, resimulated, NORMAL_SCENARIO, stored_summary["created_at"]
                )
                events_from_stored = event_rows(run_id, stored.events)
                events_from_replay = event_rows(run_id, resimulated.events)

            for rebuilt in (summary_from_stored, summary_from_replay):
                for key, value in rebuilt.items():
                    if key in ("run_id", "created_at"):
                        continue
                    assert stored_summary[key] == value, key
            assert events_from_stored == stored_events
            assert events_from_replay == stored_events

            result = ReplayService(conn).replay(run_id)
            assert result["matches_original"]
            row = conn.execute(
                "SELECT matches_original FROM whatif_result WHERE id=?", (result["id"],)
            ).fetchone()
            assert row["matches_original"] == 1
        finally:
            conn.close()
