"""Run pause, resume and cancel tests (task 12.4).

Requirements 11.2, 11.3, 11.5-11.9, 17.12.
"""

from __future__ import annotations

import pytest

from ghostshift.persistence.db import connect
from ghostshift.services.plans import (
    OUTCOMES,
    ForecastPair,
    ForecastRecord,
    ForecastValue,
    PlanService,
)
from ghostshift.services.runs import RunError, RunService

SEED = 123456789012345678901234567890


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
    c = connect(tmp_path / "life.sqlite3")
    yield c
    c.close()


@pytest.fixture()
def plans(conn):
    return PlanService(conn, StubProvider())


@pytest.fixture()
def svc(conn):
    return RunService(conn, seed_source=lambda: SEED)


@pytest.fixture()
def run_id(plans, svc):
    rid = plans.create_plan(5, "baseline")["run_id"]
    svc.start(rid)
    return rid


def row(conn, rid):
    return conn.execute("SELECT * FROM run WHERE id=?", (rid,)).fetchone()


def snapshot(conn):
    return (
        [tuple(r) for r in conn.execute("SELECT * FROM package ORDER BY 1, 2")],
        [tuple(r) for r in conn.execute("SELECT * FROM interruption ORDER BY 1, 2")],
        [tuple(r) for r in conn.execute("SELECT * FROM run_event ORDER BY 1, 2")],
    )


def test_pause_keeps_clock_and_cursor(conn, svc, run_id) -> None:
    before = row(conn, run_id)["sample_id"] or 0
    svc.pause(run_id, clock_ticks=1234, event_cursor=17)
    r = row(conn, run_id)
    assert r["state"] == "paused"
    assert (r["clock_ticks"], r["event_cursor"]) == (1234, 17)
    assert r["sample_id"] == before + 1


def test_resume_returns_to_running(conn, svc, run_id) -> None:
    svc.pause(run_id, clock_ticks=500, event_cursor=3)
    svc.resume(run_id)
    r = row(conn, run_id)
    assert r["state"] == "running"
    assert (r["clock_ticks"], r["event_cursor"]) == (500, 3)


@pytest.mark.parametrize("paused_first", [False, True])
def test_cancel_from_running_and_paused(conn, svc, run_id, paused_first) -> None:
    svc.pause(run_id, clock_ticks=900, event_cursor=4)
    if not paused_first:
        svc.resume(run_id)
    svc.cancel(run_id)
    r = row(conn, run_id)
    assert r["state"] == "cancelled"
    assert r["ended_at"] is not None
    assert (r["clock_ticks"], r["event_cursor"]) == (900, 4)


def test_cancel_frees_slot_and_keeps_timeline(conn, plans, svc, run_id) -> None:
    seed_before = row(conn, run_id)
    rows_before = snapshot(conn)
    svc.cancel(run_id)
    after = row(conn, run_id)
    assert (after["root_seed"], after["realization_hash"], after["rng_details_json"]) == (
        seed_before["root_seed"],
        seed_before["realization_hash"],
        seed_before["rng_details_json"],
    )
    assert snapshot(conn) == rows_before
    assert len(rows_before[0]) == 5000

    new = plans.create_plan(5, "baseline")["run_id"]
    svc.start(new)
    assert row(conn, new)["state"] == "running"


@pytest.mark.parametrize("terminal", ["cancelled", "completed", "failed"])
@pytest.mark.parametrize("op", ["resume", "pause", "cancel"])
def test_terminal_runs_reject_transitions(conn, svc, run_id, terminal, op) -> None:
    if terminal == "completed":
        conn.execute(
            "INSERT INTO run_summary VALUES (?,1,100,200,300,7,'{}',10,20,2,3,4000,0,'{}','t')",
            (run_id,),
        )
        seq = conn.execute("INSERT INTO ledger DEFAULT VALUES").lastrowid
        conn.execute(
            "UPDATE run SET state='completed', completion_seq=? WHERE id=?", (seq, run_id)
        )
    else:
        conn.execute("UPDATE run SET state=? WHERE id=?", (terminal, run_id))
    before = tuple(row(conn, run_id))
    with pytest.raises(RunError) as err:
        getattr(svc, op)(run_id)
    assert err.value.code == "ILLEGAL_TRANSITION"
    assert tuple(row(conn, run_id)) == before


def test_pause_on_planned_is_illegal(conn, plans, svc) -> None:
    rid = plans.create_plan(5, "baseline")["run_id"]
    with pytest.raises(RunError) as err:
        svc.pause(rid)
    assert err.value.code == "ILLEGAL_TRANSITION"
    assert row(conn, rid)["state"] == "planned"


def test_unknown_run(svc) -> None:
    with pytest.raises(RunError) as err:
        svc.cancel("missing")
    assert err.value.code == "RUN_NOT_FOUND"
