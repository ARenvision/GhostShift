"""Plan service tests (task 12.1): T1 atomicity, fingerprint, stale, refresh.

Requirements 10.4-10.7, 10.9, 10.10, 11.20. The stub provider is test-only.
"""

from __future__ import annotations

import itertools
import json

import pytest

from ghostshift.engine.config import NORMAL_SCENARIO, ScenarioSpec
from ghostshift.persistence.db import connect
from ghostshift.services import plans as plans_mod
from ghostshift.services.plans import (
    ForecastPair,
    ForecastRecord,
    ForecastValue,
    PlanError,
    PlanService,
    forecast_fingerprint,
)

_n = itertools.count(1)


class StubProvider:
    """Test-only provider: baseline always available, neural unavailable."""

    def forecast(self, history, window_length, spec):
        values = tuple(
            ForecastValue(o, 1.0, 2.0, "count" if o == "defect_count" else "minutes")
            for o in plans_mod.OUTCOMES
        )
        return ForecastPair(
            neural=ForecastRecord("neural", "unavailable", "insufficient_history"),
            baseline=ForecastRecord("baseline", "available", values=values),
        )


@pytest.fixture()
def conn(tmp_path):
    c = connect(tmp_path / "plans.sqlite3")
    yield c
    c.close()


@pytest.fixture()
def svc(conn):
    return PlanService(conn, StubProvider())


def complete_comparable_run(conn, config_id: str) -> str:
    k = next(_n)
    pid, rid = f"hp{k}", f"hr{k}"
    conn.execute(
        "INSERT INTO plan VALUES (?,1,?,5,0,'[]','ffp','baseline','{}','baseline','{}',1,1,'t')",
        (pid, config_id),
    )
    conn.execute(
        "INSERT INTO run (id, schema_version, plan_id, config_id, origin, state, "
        "engine_version, created_at) VALUES (?,1,?,?,'interactive','planned','1.0.0','t')",
        (rid, pid, config_id),
    )
    conn.execute("UPDATE run SET state='running' WHERE id=?", (rid,))
    conn.execute(
        "INSERT INTO run_summary VALUES (?,1,100,200,300,7,'{}',10,20,2,3,4000,0,'{}','t')",
        (rid,),
    )
    seq = conn.execute("INSERT INTO ledger DEFAULT VALUES").lastrowid
    conn.execute("UPDATE run SET state='completed', completion_seq=? WHERE id=?", (seq, rid))
    return rid


def count(conn, table: str) -> int:
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def test_create_plan_commits_everything(conn, svc) -> None:
    ids = svc.create_plan(5, "baseline")
    plan = conn.execute("SELECT * FROM plan WHERE id=?", (ids["plan_id"],)).fetchone()
    assert plan["initial_basis"] == "baseline" and plan["frozen_seq"] is None
    assert json.loads(plan["target_values_json"]) == json.loads(plan["initial_target_values_json"])
    assert json.loads(plan["target_values_json"])["defect_count"] == 2.0
    assert count(conn, "forecast") == 2
    assert count(conn, "forecast_value") == 5
    neural = conn.execute("SELECT * FROM forecast WHERE method='neural'").fetchone()
    assert neural["status"] == "unavailable" and neural["unavailable_reason"]
    run = conn.execute("SELECT * FROM run").fetchone()
    assert run["state"] == "planned" and run["id"] == ids["run_id"]
    assert run["root_seed"] is None and run["realization_hash"] is None
    assert not svc.stale(ids["plan_id"])


def test_config_snapshot_is_reused(conn, svc) -> None:
    svc.create_plan(5, "baseline")
    svc.create_plan(6, "baseline")
    assert count(conn, "config_snapshot") == 1
    assert count(conn, "plan") == 2


def test_failure_after_forecast_insert_persists_nothing(conn, svc, monkeypatch) -> None:
    def boom(self, rows):
        raise RuntimeError("injected")

    monkeypatch.setattr(plans_mod.ForecastRepo, "insert_values", boom)
    with pytest.raises(RuntimeError, match="injected"):
        svc.create_plan(5, "baseline")
    for table in ("config_snapshot", "plan", "forecast", "forecast_value", "run"):
        assert count(conn, table) == 0, table


def test_no_realization_rows_after_create(conn, svc) -> None:
    svc.create_plan(5, "baseline")
    for table in ("package", "interruption", "run_event", "run_summary"):
        assert count(conn, table) == 0, table
    row = conn.execute("SELECT root_seed, rng_details_json, realization_hash FROM run").fetchone()
    assert tuple(row) == (None, None, None)


def test_fingerprint_changes_with_window_and_history_ids() -> None:
    base = forecast_fingerprint("cfg", 5, ["a", "b"])
    assert base == forecast_fingerprint("cfg", 5, ["a", "b"])
    assert base != forecast_fingerprint("cfg", 6, ["a", "b"])
    assert base != forecast_fingerprint("cfg", 5, ["a", "c"])
    assert base != forecast_fingerprint("cfg", 5, ["b", "a"])
    assert base != forecast_fingerprint("cfg2", 5, ["a", "b"])


def test_plan_fingerprint_differs_by_window(conn, svc) -> None:
    a = svc.create_plan(5, "baseline")["plan_id"]
    b = svc.create_plan(6, "baseline")["plan_id"]
    fp = {
        r["id"]: r["forecast_fingerprint"] for r in conn.execute("SELECT * FROM plan").fetchall()
    }
    assert fp[a] != fp[b]


def test_stale_after_comparable_run_completes(conn, svc) -> None:
    ids = svc.create_plan(5, "baseline")
    assert not svc.stale(ids["plan_id"])
    config_id = conn.execute("SELECT id FROM config_snapshot").fetchone()[0]
    complete_comparable_run(conn, config_id)
    assert svc.stale(ids["plan_id"])


def test_refresh_cancels_old_run_and_creates_new(conn, svc) -> None:
    old = svc.create_plan(5, "baseline")
    config_id = conn.execute("SELECT id FROM config_snapshot").fetchone()[0]
    hist = complete_comparable_run(conn, config_id)
    new = svc.refresh(old["plan_id"])
    assert new["plan_id"] != old["plan_id"] and new["run_id"] != old["run_id"]
    states = {r["id"]: r["state"] for r in conn.execute("SELECT id, state FROM run")}
    assert states[old["run_id"]] == "cancelled"
    assert states[new["run_id"]] == "planned"
    new_plan = conn.execute("SELECT * FROM plan WHERE id=?", (new["plan_id"],)).fetchone()
    assert json.loads(new_plan["history_run_ids_json"]) == [hist]
    assert not svc.stale(new["plan_id"])
    # older forecasts stay archived
    assert count(conn, "forecast") == 4
    old_forecasts = conn.execute(
        "SELECT COUNT(*) FROM forecast WHERE plan_id=?", (old["plan_id"],)
    ).fetchone()[0]
    assert old_forecasts == 2


def test_refresh_rejects_non_planned_run(conn, svc) -> None:
    old = svc.create_plan(5, "baseline")
    svc.refresh(old["plan_id"])
    with pytest.raises(PlanError) as err:
        svc.refresh(old["plan_id"])
    assert err.value.code == "NOT_PLANNED"
    assert count(conn, "plan") == 2


def test_non_normal_spec_rejected(conn) -> None:
    with pytest.raises(ValueError):
        PlanService(conn, StubProvider(), spec=ScenarioSpec(correction_workers=2))
    assert NORMAL_SCENARIO.correction_workers == 1


@pytest.mark.parametrize("window", [4, 21, 0, True])
def test_invalid_window_rejected(conn, svc, window) -> None:
    with pytest.raises(PlanError) as err:
        svc.create_plan(window, "baseline")
    assert err.value.code == "INVALID_WINDOW"
    assert count(conn, "plan") == 0


def test_unavailable_basis_rejected(conn, svc) -> None:
    with pytest.raises(PlanError) as err:
        svc.create_plan(5, "neural")
    assert err.value.code == "BASIS_UNAVAILABLE"
    assert count(conn, "plan") == 0
