"""Property 12 (task 12.15): replay and what-if isolation from production history.

Validates Requirements 12.9, 24.2, 24.3, 24.4, 24.5, 20.26.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from ghostshift.engine.config import NORMAL_SCENARIO
from ghostshift.forecast.evaluate import evaluate
from ghostshift.persistence.comparable import build_comparable_key
from ghostshift.persistence.db import connect
from ghostshift.persistence.repositories import HistoryRepo
from ghostshift.services.analysis import (
    NOT_PRODUCTION_LABEL,
    ReplayService,
    StaffingService,
)
from ghostshift.services.plans import (
    OUTCOMES,
    ForecastPair,
    ForecastRecord,
    ForecastValue,
    PlanService,
)
from ghostshift.services.runs import RunService

# Feature: ghostshift-production-intelligence, Property 12: Replay and what-if isolation from production history

SEED = 987654321098765432109876543210
PROTECTED_TABLES = ("run", "run_summary", "forecast", "forecast_value", "plan")


class StubProvider:
    """Both forecasts available, so completed runs are scored in v_forecast_error."""

    def forecast(self, history, window_length, spec):
        def record(method: str, raw: float) -> ForecastRecord:
            values = tuple(
                ForecastValue(o, raw, raw + 1.0, "count" if o == "defect_count" else "minutes")
                for o in OUTCOMES
            )
            return ForecastRecord(method, "available", values=values)

        return ForecastPair(neural=record("neural", 1.0), baseline=record("baseline", 2.0))


def snapshot(conn) -> dict[str, list[tuple]]:
    return {
        t: [tuple(r) for r in conn.execute(f"SELECT * FROM {t} ORDER BY 1, 2").fetchall()]
        for t in PROTECTED_TABLES
    }


def evaluation_view(conn) -> tuple:
    report = evaluate(conn)
    return (
        tuple(report["target_run_ids"]),
        json.dumps(report["outcomes"], sort_keys=True, default=str),
    )


operations = st.lists(
    st.one_of(
        st.tuples(st.just("what_if"), st.integers(min_value=1, max_value=4), st.integers(0, 2)),
        st.tuples(st.just("replay"), st.just(0), st.integers(0, 2)),
    ),
    min_size=1,
    max_size=5,
)


@settings(max_examples=10, deadline=None, database=None)
@given(n_runs=st.integers(min_value=1, max_value=3), ops=operations)
def test_replay_and_what_if_are_isolated_from_production_history(n_runs, ops) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        conn = connect(Path(tmp) / "isolation.sqlite3")
        try:
            provider = StubProvider()
            run_ids: list[str] = []
            for i in range(n_runs):
                runs = RunService(conn, seed_source=lambda i=i: SEED + i)
                ids = PlanService(conn, provider).create_plan(5, "baseline")
                runs.start(ids["run_id"])
                runs.complete(ids["run_id"])
                run_ids.append(ids["run_id"])

            # A planned Plan created before the calls.
            plans = PlanService(conn, provider)
            planned = plans.create_plan(5, "baseline")
            plan_before = conn.execute(
                "SELECT forecast_fingerprint FROM plan WHERE id=?", (planned["plan_id"],)
            ).fetchone()[0]

            engine_version = conn.execute(
                "SELECT engine_version FROM run WHERE id=?", (run_ids[0],)
            ).fetchone()[0]
            key = build_comparable_key(NORMAL_SCENARIO, engine_version)
            history_before = HistoryRepo(conn).comparable_history(key, 20).run_ids
            assert set(history_before) == set(run_ids)
            eval_before = evaluation_view(conn)
            rows_before = snapshot(conn)
            whatif_count = 0

            for kind, workers, idx in ops:
                target = run_ids[idx % len(run_ids)]
                if kind == "what_if":
                    StaffingService(conn).what_if(target, workers)
                else:
                    ReplayService(conn).replay(target)
                whatif_count += 1

                assert HistoryRepo(conn).comparable_history(key, 20).run_ids == history_before
                plan_after = conn.execute(
                    "SELECT forecast_fingerprint FROM plan WHERE id=?", (planned["plan_id"],)
                ).fetchone()[0]
                assert plan_after == plan_before
                assert plans.stale(planned["plan_id"]) is False
                assert evaluation_view(conn) == eval_before
                assert snapshot(conn) == rows_before

                results = conn.execute("SELECT kind, result_json FROM whatif_result").fetchall()
                assert len(results) == whatif_count
                for row in results:
                    assert row["kind"] in {"what_if", "replay"}
                    assert NOT_PRODUCTION_LABEL in row["result_json"]
        finally:
            conn.close()
