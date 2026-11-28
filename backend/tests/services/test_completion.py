"""Completion (T3), immediate finish and idempotency tests (task 12.6).

Requirements 10.9, 10.10, 11.14, 11.20, 17.6, 17.13, 8.13.
"""

from __future__ import annotations

import json

import pytest

from ghostshift.engine.config import NORMAL_SCENARIO
from ghostshift.engine.metrics import metrics
from ghostshift.engine.realization import draw_realization
from ghostshift.engine.simulate import simulate
from ghostshift.persistence.comparable import build_comparable_key
from ghostshift.persistence.db import connect
from ghostshift.persistence.repositories import HistoryRepo
from ghostshift.services import completion as completion_mod
from ghostshift.services.plans import (
    OUTCOMES,
    ForecastPair,
    ForecastRecord,
    ForecastValue,
    PlanService,
)
from ghostshift.services.runs import RunError, RunService

SEED = 987654321098765432109876543210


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
    c = connect(tmp_path / "completion.sqlite3")
    yield c
    c.close()


@pytest.fixture()
def svc(conn):
    return RunService(conn, seed_source=lambda: SEED)


@pytest.fixture()
def running(conn, svc):
    ids = PlanService(conn, StubProvider()).create_plan(5, "baseline")
    svc.start(ids["run_id"])
    return ids["run_id"]


def count(conn, table: str) -> int:
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def run_row(conn, run_id: str):
    return conn.execute("SELECT * FROM run WHERE id=?", (run_id,)).fetchone()


def test_complete_writes_one_summary_and_staffing_row(conn, svc, running) -> None:
    summary = svc.complete(running)
    run = run_row(conn, running)
    assert run["state"] == "completed"
    assert run["completion_seq"] is not None
    assert count(conn, "run_summary") == 1
    assert count(conn, "staffing_analysis") == 1
    assert summary["run_id"] == running

    staffing = conn.execute("SELECT * FROM staffing_analysis").fetchone()
    result = json.loads(staffing["result_json"])
    assert result["plan_vs_actual"]["plan_id"] == run["plan_id"]
    assert result["plan_vs_actual"]["actual"]["defect_count"] == summary["defect_count"]


def test_summary_equals_engine_metrics(conn, svc, running) -> None:
    summary = svc.complete(running)
    tl = simulate(NORMAL_SCENARIO, draw_realization(SEED))
    m = metrics(tl, NORMAL_SCENARIO)
    assert summary["t_line_ticks"] == m.t_line
    assert summary["t_finish_ticks"] == m.t_finish
    assert summary["correction_work_ticks"] == m.correction_load_ticks
    assert summary["full_stop_ticks"] == m.full_stop_ticks
    assert summary["slowdown_loss_ticks"] == m.slowdown_loss_ticks
    assert summary["queue_peak"] == m.queue_peak
    assert summary["accepted_at_shift_end"] == m.accepted_at_shift_end
    assert summary["interruption_count"] == len(tl.interruptions)
    assert summary["empty_schedule"] == int(m.empty_schedule)
    assert json.loads(summary["metrics_json"]) == m.to_json()
    totals = json.loads(summary["category_totals_json"])
    assert isinstance(totals, dict)
    assert sum(totals.values()) == summary["defect_count"] == sum(1 for p in tl.packages if p.affected)


def test_repeated_complete_writes_nothing(conn, svc, running) -> None:
    first = svc.complete(running)
    ledger = count(conn, "ledger")
    before = run_row(conn, running)
    again = svc.complete(running)
    assert tuple(again) == tuple(first)
    assert count(conn, "run_summary") == 1
    assert count(conn, "staffing_analysis") == 1
    assert count(conn, "ledger") == ledger
    assert tuple(run_row(conn, running)) == tuple(before)
    assert tuple(svc.finish(running)) == tuple(first)
    assert count(conn, "ledger") == ledger


def test_finish_commits_t_finish_and_last_seq(conn, svc, running) -> None:
    summary = svc.finish(running)
    run = run_row(conn, running)
    last_seq = conn.execute(
        "SELECT MAX(seq) FROM run_event WHERE run_id=?", (running,)
    ).fetchone()[0]
    assert run["state"] == "completed"
    assert run["clock_ticks"] == summary["t_finish_ticks"]
    assert run["event_cursor"] == last_seq
    assert count(conn, "run_summary") == 1


def test_complete_on_planned_run_raises(conn, svc) -> None:
    ids = PlanService(conn, StubProvider()).create_plan(5, "baseline")
    with pytest.raises(RunError) as err:
        svc.complete(ids["run_id"])
    assert err.value.code == "ILLEGAL_TRANSITION"
    assert count(conn, "run_summary") == 0


def test_complete_on_paused_run_raises(conn, svc, running) -> None:
    svc.pause(running)
    with pytest.raises(RunError) as err:
        svc.complete(running)
    assert err.value.code == "ILLEGAL_TRANSITION"
    with pytest.raises(RunError):
        svc.finish(running)
    assert run_row(conn, running)["state"] == "paused"
    assert count(conn, "run_summary") == 0
    # The schema trigger agrees: paused -> completed is not allowed.
    with pytest.raises(Exception, match="ILLEGAL_TRANSITION|SUMMARY_REQUIRED"):
        conn.execute("UPDATE run SET state='completed' WHERE id=?", (running,))


def test_error_inside_t3_leaves_run_running(conn, svc, running, monkeypatch) -> None:
    def boom(self, row):
        raise RuntimeError("injected")

    monkeypatch.setattr(completion_mod.AnalysisRepo, "insert_staffing_analysis", boom)
    with pytest.raises(RuntimeError, match="injected"):
        svc.complete(running)
    run = run_row(conn, running)
    assert run["state"] == "running"
    assert run["completion_seq"] is None
    assert count(conn, "run_summary") == 0
    assert count(conn, "staffing_analysis") == 0


def test_completed_run_appears_in_comparable_history(conn, svc, running) -> None:
    svc.complete(running)
    run = run_row(conn, running)
    key = build_comparable_key(NORMAL_SCENARIO, run["engine_version"])
    history = HistoryRepo(conn).comparable_history(key, 5)
    assert history.run_ids == (running,)
