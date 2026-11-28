"""Start preconditions and stale-forecast rejection (task 12.9).

Feature: ghostshift-production-intelligence, Property 15: Stale forecast rejection at start

Validates Requirements 10.12, 10.13, 10.14, 10.16, 11.13 and 20.24.
"""

from __future__ import annotations

import itertools
import tempfile
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from ghostshift.engine.config import NORMAL_SCENARIO
from ghostshift.persistence.db import connect
from ghostshift.services.plans import (
    ENGINE_VERSION,
    OUTCOMES,
    ForecastPair,
    ForecastRecord,
    ForecastValue,
    PlanService,
    config_fingerprint,
    forecast_fingerprint,
)
from ghostshift.services.runs import RunError, RunService

SEED = 987654321098765432109876543210
_n = itertools.count(1)
TIMELINE_TABLES = ("package", "interruption", "run_event")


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


def count(conn, table: str) -> int:
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def state_of(conn, run_id: str) -> str:
    return conn.execute("SELECT state FROM run WHERE id=?", (run_id,)).fetchone()[0]


def table_counts(conn) -> dict[str, int]:
    return {t: count(conn, t) for t in (*TIMELINE_TABLES, "plan", "run", "run_summary")}


def add_completed_run(conn, config_id: str, origin: str) -> str:
    k = next(_n)
    pid, rid = f"xp{k}", f"xr{k}"
    conn.execute(
        "INSERT INTO plan VALUES (?,1,?,5,0,'[]','ffp','baseline','{}','baseline','{}',1,1,'t')",
        (pid, config_id),
    )
    conn.execute(
        "INSERT INTO run (id, schema_version, plan_id, config_id, origin, state, "
        "engine_version, created_at) VALUES (?,1,?,?,?,'planned',?,'t')",
        (rid, pid, config_id, origin, ENGINE_VERSION),
    )
    conn.execute("UPDATE run SET state='running' WHERE id=?", (rid,))
    conn.execute(
        "INSERT INTO run_summary VALUES (?,1,100,200,300,7,'{}',10,20,2,3,4000,0,'{}','t')",
        (rid,),
    )
    seq = conn.execute("INSERT INTO ledger DEFAULT VALUES").lastrowid
    conn.execute("UPDATE run SET state='completed', completion_seq=? WHERE id=?", (seq, rid))
    return rid


def add_planned_with_fingerprint(conn, config_id: str, window: int, fingerprint: str) -> str:
    """A planned Run whose stored fingerprint was computed from different inputs."""
    k = next(_n)
    pid, rid = f"sp{k}", f"sr{k}"
    conn.execute(
        "INSERT INTO plan VALUES (?,1,?,?,0,'[]',?,'baseline','{}','baseline','{}',NULL,1,'t')",
        (pid, config_id, window, fingerprint),
    )
    conn.execute(
        "INSERT INTO run (id, schema_version, plan_id, config_id, state, engine_version, "
        "created_at) VALUES (?,1,?,?,'planned',?,'t')",
        (rid, pid, config_id, ENGINE_VERSION),
    )
    return rid


def config_id_of(conn) -> str:
    return conn.execute("SELECT id FROM config_snapshot").fetchone()[0]


def assert_rejected_clean(conn, run_id: str, before: dict[str, int], code: str) -> None:
    run = conn.execute("SELECT * FROM run WHERE id=?", (run_id,)).fetchone()
    assert run["state"] == "planned"
    assert run["root_seed"] is None and run["realization_hash"] is None
    assert run["started_seq"] is None
    assert conn.execute(
        "SELECT frozen_seq FROM plan WHERE id=?", (run["plan_id"],)
    ).fetchone()[0] is None
    assert table_counts(conn) == before


@pytest.fixture()
def conn(tmp_path):
    c = connect(tmp_path / "stale.sqlite3")
    yield c
    c.close()


@pytest.fixture()
def plans(conn):
    return PlanService(conn, StubProvider())


@pytest.fixture()
def svc(conn):
    return RunService(conn, seed_source=lambda: SEED)


# ------------------------------------------------------- ALREADY_STARTED wins


@pytest.mark.parametrize("target", ["running", "paused", "completed"])
def test_already_started_even_when_fingerprint_stale(conn, plans, svc, target) -> None:
    ids = plans.create_plan(5, "baseline")
    svc.start(ids["run_id"])
    if target == "paused":
        svc.pause(ids["run_id"])
    elif target == "completed":
        conn.execute(
            "INSERT INTO run_summary VALUES (?,1,100,200,300,7,'{}',10,20,2,3,4000,0,'{}','t')",
            (ids["run_id"],),
        )
        seq = conn.execute("INSERT INTO ledger DEFAULT VALUES").lastrowid
        conn.execute(
            "UPDATE run SET state='completed', completion_seq=? WHERE id=?",
            (seq, ids["run_id"]),
        )
    # make the fingerprint stale: configuration changes, and a Comparable_Run appears
    conn.execute("UPDATE run SET engine_version='9.9.9' WHERE id=?", (ids["run_id"],))
    if target == "completed":
        add_completed_run(conn, config_id_of(conn), "generated")
    before = table_counts(conn)
    with pytest.raises(RunError) as err:
        svc.start(ids["run_id"])
    assert err.value.code == "ALREADY_STARTED"
    assert table_counts(conn) == before
    assert state_of(conn, ids["run_id"]) == target


# ---------------------------------------------------------- stale rejections


def test_changed_configuration_is_stale(conn, plans, svc) -> None:
    ids = plans.create_plan(5, "baseline")
    conn.execute("UPDATE run SET engine_version='2.0.0' WHERE id=?", (ids["run_id"],))
    before = table_counts(conn)
    with pytest.raises(RunError) as err:
        svc.start(ids["run_id"])
    assert err.value.code == "STALE_FORECAST"
    assert_rejected_clean(conn, ids["run_id"], before, "STALE_FORECAST")


def test_changed_window_length_is_stale(conn, plans, svc) -> None:
    first = plans.create_plan(5, "baseline")
    cfg = config_id_of(conn)
    other = forecast_fingerprint(config_fingerprint(NORMAL_SCENARIO, ENGINE_VERSION), 6, [])
    run_id = add_planned_with_fingerprint(conn, cfg, 5, other)
    before = table_counts(conn)
    with pytest.raises(RunError) as err:
        svc.start(run_id)
    assert err.value.code == "STALE_FORECAST"
    assert_rejected_clean(conn, run_id, before, "STALE_FORECAST")
    assert state_of(conn, first["run_id"]) == "planned"


def test_changed_eligible_id_list_is_stale(conn, plans, svc) -> None:
    ids = plans.create_plan(5, "baseline")
    add_completed_run(conn, config_id_of(conn), "interactive")
    before = table_counts(conn)
    with pytest.raises(RunError) as err:
        svc.start(ids["run_id"])
    assert err.value.code == "STALE_FORECAST"
    assert_rejected_clean(conn, ids["run_id"], before, "STALE_FORECAST")
    assert plans.stale(ids["plan_id"]) is True


def test_generated_comparable_run_completion_makes_plan_stale(conn, plans, svc) -> None:
    ids = plans.create_plan(5, "baseline")
    assert plans.stale(ids["plan_id"]) is False
    add_completed_run(conn, config_id_of(conn), "generated")
    assert plans.stale(ids["plan_id"]) is True
    before = table_counts(conn)
    with pytest.raises(RunError) as err:
        svc.start(ids["run_id"])
    assert err.value.code == "STALE_FORECAST"
    assert_rejected_clean(conn, ids["run_id"], before, "STALE_FORECAST")


# ------------------------------------------------------------ second tab


def test_second_tab_generated_completion_rejects_start_then_refresh_succeeds(tmp_path) -> None:
    path = tmp_path / "tabs.sqlite3"
    conn1, conn2 = connect(path), connect(path)
    try:
        plans1 = PlanService(conn1, StubProvider())
        svc1 = RunService(conn1, seed_source=lambda: SEED)
        plan_a = plans1.create_plan(5, "baseline")

        # tab 2 completes a generated Comparable_Run after plan A was created
        plans2 = PlanService(conn2, StubProvider())
        plan_b = plans2.create_plan(5, "baseline")
        RunService(conn2, seed_source=lambda: SEED).start(plan_b["run_id"])
        conn2.execute(
            "INSERT INTO run_summary VALUES (?,1,100,200,300,7,'{}',10,20,2,3,4000,0,'{}','t')",
            (plan_b["run_id"],),
        )
        seq = conn2.execute("INSERT INTO ledger DEFAULT VALUES").lastrowid
        conn2.execute(
            "UPDATE run SET state='completed', completion_seq=? WHERE id=?",
            (seq, plan_b["run_id"]),
        )
        generated = add_completed_run(conn2, config_id_of(conn2), "generated")

        before = table_counts(conn1)
        with pytest.raises(RunError) as err:
            svc1.start(plan_a["run_id"])
        assert err.value.code == "STALE_FORECAST"
        assert_rejected_clean(conn1, plan_a["run_id"], before, "STALE_FORECAST")
        assert generated in [
            r[0] for r in conn1.execute("SELECT id FROM run WHERE state='completed'")
        ]

        fresh = plans1.refresh(plan_a["plan_id"])
        assert state_of(conn1, plan_a["run_id"]) == "cancelled"
        assert state_of(conn1, fresh["run_id"]) == "planned"
        started = svc1.start(fresh["run_id"])
        assert started["run_id"] == fresh["run_id"]
        assert state_of(conn1, fresh["run_id"]) == "running"
    finally:
        conn1.close()
        conn2.close()


# ------------------------------------------------- Property 15 (Hypothesis)


@settings(max_examples=30, deadline=None, database=None)
@given(
    change=st.sampled_from(["none", "config", "window", "history"]),
    window=st.integers(min_value=5, max_value=20),
    origin=st.sampled_from(["interactive", "generated"]),
)
def test_property_15_stale_forecast_rejection_at_start(change, window, origin) -> None:
    """Feature: ghostshift-production-intelligence, Property 15: Stale forecast rejection at start

    **Validates: Requirements 10.12, 10.13, 10.14, 10.16, 11.13, 20.24**
    """
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        conn = connect(Path(tmp) / "p15.sqlite3")
        try:
            plans = PlanService(conn, StubProvider())
            svc = RunService(conn, seed_source=lambda: SEED)
            ids = plans.create_plan(window, "baseline")
            run_id = ids["run_id"]
            cfg = config_id_of(conn)

            if change == "config":
                conn.execute("UPDATE run SET engine_version='3.1.4' WHERE id=?", (run_id,))
            elif change == "window":
                other_window = window + 1 if window < 20 else window - 1
                fp = forecast_fingerprint(
                    config_fingerprint(NORMAL_SCENARIO, ENGINE_VERSION), other_window, []
                )
                run_id = add_planned_with_fingerprint(conn, cfg, window, fp)
            elif change == "history":
                add_completed_run(conn, cfg, origin)

            before = table_counts(conn)
            if change == "none":
                result = svc.start(run_id)
                assert result["run_id"] == run_id
                assert state_of(conn, run_id) == "running"
                assert count(conn, "package") == 5000
            else:
                with pytest.raises(RunError) as err:
                    svc.start(run_id)
                assert err.value.code == "STALE_FORECAST"
                assert_rejected_clean(conn, run_id, before, "STALE_FORECAST")
        finally:
            conn.close()
