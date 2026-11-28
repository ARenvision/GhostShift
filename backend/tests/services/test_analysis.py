"""StaffingService and ReplayService isolation tests (task 12.8).

Requirements 5.4, 9.7, 9.12, 24.1, 24.2, 24.3, 24.5, 24.6.
"""

from __future__ import annotations

import json
import random
import secrets

import numpy as np
import pytest

from ghostshift.engine.config import NORMAL_SCENARIO
from ghostshift.persistence.comparable import build_comparable_key
from ghostshift.persistence.db import connect
from ghostshift.persistence.repositories import HistoryRepo
from ghostshift.services.analysis import (
    NOT_PRODUCTION_LABEL,
    RandomnessForbidden,
    ReplayService,
    StaffingService,
    random_tripwire,
)
from ghostshift.services.plans import (
    OUTCOMES,
    ForecastPair,
    ForecastRecord,
    ForecastValue,
    PlanService,
)
from ghostshift.services.runs import RunService

SEED = 987654321098765432109876543210
PROTECTED_TABLES = (
    "run_summary", "plan", "forecast", "forecast_value", "forecast_category",
    "run_event", "staffing_analysis",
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


@pytest.fixture()
def conn(tmp_path):
    c = connect(tmp_path / "analysis.sqlite3")
    yield c
    c.close()


@pytest.fixture()
def run_id(conn):
    svc = RunService(conn, seed_source=lambda: SEED)
    ids = PlanService(conn, StubProvider()).create_plan(5, "baseline")
    svc.start(ids["run_id"])
    svc.complete(ids["run_id"])
    return ids["run_id"]


def snapshot(conn) -> dict[str, list[tuple]]:
    return {
        t: [tuple(r) for r in conn.execute(f"SELECT * FROM {t} ORDER BY 1, 2").fetchall()]
        for t in PROTECTED_TABLES
    }


def test_what_if_stores_rows_and_leaves_originals_untouched(conn, run_id) -> None:
    before = snapshot(conn)
    svc = StaffingService(conn)
    for workers in (1, 2, 3):
        out = svc.what_if(run_id, workers)
        assert out["workers"] == workers
    rows = conn.execute("SELECT * FROM whatif_result ORDER BY created_at, id").fetchall()
    assert len(rows) == 3
    assert sorted(r["workers"] for r in rows) == [1, 2, 3]
    assert all(r["kind"] == "what_if" and r["run_id"] == run_id for r in rows)
    assert snapshot(conn) == before


def test_what_if_with_stored_worker_count_matches_original_finish(conn, run_id) -> None:
    out = StaffingService(conn).what_if(run_id, NORMAL_SCENARIO.correction_workers)
    summary = conn.execute("SELECT * FROM run_summary WHERE run_id=?", (run_id,)).fetchone()
    assert out["t_finish_ticks"] == summary["t_finish_ticks"]


def test_replay_matches_original(conn, run_id) -> None:
    before = snapshot(conn)
    out = ReplayService(conn).replay(run_id)
    assert out["matches_original"] is True
    assert out["seed_replay_matches_hash"] is True
    row = conn.execute("SELECT * FROM whatif_result WHERE kind='replay'").fetchone()
    assert row["matches_original"] == 1
    assert snapshot(conn) == before


def test_tripwire_raises_on_random_calls(monkeypatch) -> None:
    with random_tripwire():
        with pytest.raises(RandomnessForbidden):
            random.random()
        with pytest.raises(RandomnessForbidden):
            secrets.token_hex(4)
        with pytest.raises(RandomnessForbidden):
            np.random.default_rng(1)
    # Restored afterwards.
    assert 0.0 <= random.random() < 1.0
    assert len(secrets.token_hex(4)) == 8
    assert np.random.default_rng(1).integers(0, 2) in (0, 1)


def test_whatif_rows_stay_out_of_history_and_forecast_error(conn, run_id) -> None:
    run = conn.execute("SELECT * FROM run WHERE id=?", (run_id,)).fetchone()
    key = build_comparable_key(NORMAL_SCENARIO, run["engine_version"])
    history_before = HistoryRepo(conn).comparable_history(key, 5).run_ids
    error_before = [tuple(r) for r in conn.execute("SELECT * FROM v_forecast_error")]

    StaffingService(conn).what_if(run_id, 2)
    ReplayService(conn).replay(run_id)

    assert HistoryRepo(conn).comparable_history(key, 5).run_ids == history_before
    assert [tuple(r) for r in conn.execute("SELECT * FROM v_forecast_error")] == error_before


def test_results_carry_not_production_label(conn, run_id) -> None:
    StaffingService(conn).what_if(run_id, 2)
    ReplayService(conn).replay(run_id)
    rows = conn.execute("SELECT * FROM whatif_result").fetchall()
    assert len(rows) == 2
    for r in rows:
        assert json.loads(r["result_json"])["label"] == NOT_PRODUCTION_LABEL
