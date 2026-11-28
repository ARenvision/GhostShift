"""Plan target edits and plan freeze tests (task 12.2).

Requirements 10.3, 28.1, 28.2, 28.3; DDR-14.
"""

from __future__ import annotations

import json
import sqlite3

import pytest

from ghostshift.persistence.db import connect
from ghostshift.services import plans as plans_mod
from ghostshift.services.plans import (
    OUTCOMES,
    ForecastPair,
    ForecastRecord,
    ForecastValue,
    PlanError,
    PlanFrozen,
    PlanService,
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


ENTERED = {o: 9.0 for o in OUTCOMES}
TABLES = ("plan", "plan_change", "forecast", "forecast_value")


@pytest.fixture()
def conn(tmp_path):
    c = connect(tmp_path / "edits.sqlite3")
    yield c
    c.close()


@pytest.fixture()
def svc(conn):
    return PlanService(conn, StubProvider())


@pytest.fixture()
def ids(svc):
    return svc.create_plan(5, "baseline")


def snapshot(conn) -> dict[str, list[tuple]]:
    return {
        t: [tuple(r) for r in conn.execute(f"SELECT * FROM {t} ORDER BY 1, 2").fetchall()]
        for t in TABLES
    }


def start(conn, ids) -> None:
    seq = conn.execute("INSERT INTO ledger DEFAULT VALUES").lastrowid
    conn.execute("UPDATE plan SET frozen_seq=? WHERE id=?", (seq, ids["plan_id"]))
    conn.execute("UPDATE run SET state='running' WHERE id=?", (ids["run_id"],))


def move_to(conn, ids, state: str) -> None:
    if state == "cancelled":
        conn.execute("UPDATE run SET state='cancelled' WHERE id=?", (ids["run_id"],))
        return
    start(conn, ids)
    if state == "running":
        return
    if state == "completed":
        conn.execute(
            "INSERT INTO run_summary VALUES (?,1,100,200,300,7,'{}',10,20,2,3,4000,0,'{}','t')",
            (ids["run_id"],),
        )
        seq = conn.execute("INSERT INTO ledger DEFAULT VALUES").lastrowid
        conn.execute(
            "UPDATE run SET state='completed', completion_seq=? WHERE id=?",
            (seq, ids["run_id"]),
        )
        return
    conn.execute("UPDATE run SET state=? WHERE id=?", (state, ids["run_id"]))


def test_edit_while_planned_appends_change_and_updates(conn, svc, ids) -> None:
    before = conn.execute("SELECT * FROM plan WHERE id=?", (ids["plan_id"],)).fetchone()
    result = svc.edit_targets(ids["plan_id"], target_values=ENTERED)
    assert result["basis"] == "entered" and result["changes"] == ["basis", "target_values"]

    plan = conn.execute("SELECT * FROM plan WHERE id=?", (ids["plan_id"],)).fetchone()
    assert plan["basis"] == "entered"
    assert json.loads(plan["target_values_json"]) == ENTERED
    changes = conn.execute("SELECT * FROM plan_change ORDER BY change_seq").fetchall()
    assert [c["field"] for c in changes] == ["basis", "target_values"]
    assert changes[0]["old_value"] == "baseline" and changes[0]["new_value"] == "entered"
    assert changes[1]["old_value"] == before["target_values_json"]
    assert json.loads(changes[1]["new_value"]) == ENTERED
    assert changes[0]["change_seq"] < changes[1]["change_seq"]


def test_initial_columns_unchanged(conn, svc, ids) -> None:
    before = conn.execute("SELECT * FROM plan WHERE id=?", (ids["plan_id"],)).fetchone()
    svc.edit_targets(ids["plan_id"], target_values=ENTERED)
    svc.edit_targets(ids["plan_id"], basis="baseline")
    after = conn.execute("SELECT * FROM plan WHERE id=?", (ids["plan_id"],)).fetchone()
    assert after["initial_basis"] == before["initial_basis"] == "baseline"
    assert after["initial_target_values_json"] == before["initial_target_values_json"]
    assert after["target_values_json"] == before["target_values_json"]  # back to forecast
    assert conn.execute("SELECT COUNT(*) FROM plan_change").fetchone()[0] == 4


def test_unavailable_basis_is_rejected_without_write(conn, svc, ids) -> None:
    before = snapshot(conn)
    with pytest.raises(PlanError) as exc:
        svc.edit_targets(ids["plan_id"], basis="neural")
    assert exc.value.code == "BASIS_UNAVAILABLE"
    assert snapshot(conn) == before


def test_edit_after_start_returns_plan_frozen_and_changes_nothing(conn, svc, ids) -> None:
    svc.edit_targets(ids["plan_id"], target_values=ENTERED)
    start(conn, ids)
    before = snapshot(conn)
    with pytest.raises(PlanFrozen) as exc:
        svc.edit_targets(ids["plan_id"], target_values={o: 5.0 for o in OUTCOMES})
    assert exc.value.code == "PLAN_FROZEN"
    assert snapshot(conn) == before
    assert not conn.in_transaction


@pytest.mark.parametrize("state", ["running", "paused", "completed", "cancelled", "failed"])
def test_every_non_planned_state_rejects_edit(conn, svc, ids, state) -> None:
    move_to(conn, ids, state)
    assert conn.execute("SELECT state FROM run").fetchone()[0] == state
    before = snapshot(conn)
    with pytest.raises(PlanFrozen):
        svc.edit_targets(ids["plan_id"], target_values=ENTERED)
    assert snapshot(conn) == before


def test_trigger_abort_maps_to_plan_frozen(conn, svc, ids, monkeypatch) -> None:
    """Defense in depth: if the state check were bypassed, the trigger maps to PlanFrozen."""
    move_to(conn, ids, "running")
    real_get = plans_mod.RunRepo.get_by_plan

    def stale_read(self, plan_id):
        row = real_get(self, plan_id)
        return {"state": "planned"} if row is not None else None

    monkeypatch.setattr(plans_mod.RunRepo, "get_by_plan", stale_read)
    monkeypatch.setattr(
        plans_mod.PlanRepo, "get",
        lambda self, pid: {**dict(self.conn.execute(
            "SELECT * FROM plan WHERE id=?", (pid,)).fetchone()), "frozen_seq": None},
    )
    before = snapshot(conn)
    with pytest.raises(PlanFrozen):
        svc.edit_targets(ids["plan_id"], target_values=ENTERED)
    assert snapshot(conn) == before


def test_exception_mid_edit_leaves_no_partial_row(conn, svc, ids, monkeypatch) -> None:
    before = snapshot(conn)
    ledger_before = conn.execute("SELECT COUNT(*) FROM ledger").fetchone()[0]

    def boom(self, *args):
        raise RuntimeError("injected")

    monkeypatch.setattr(plans_mod.PlanRepo, "update_target", boom)
    with pytest.raises(RuntimeError, match="injected"):
        svc.edit_targets(ids["plan_id"], target_values=ENTERED)
    assert snapshot(conn) == before
    assert conn.execute("SELECT COUNT(*) FROM ledger").fetchone()[0] == ledger_before
    assert not conn.in_transaction


def test_triggers_still_reject_direct_changes(conn, svc, ids) -> None:
    svc.edit_targets(ids["plan_id"], target_values=ENTERED)
    with pytest.raises(sqlite3.IntegrityError, match="IMMUTABLE"):
        conn.execute("UPDATE plan SET initial_basis='entered' WHERE id=?", (ids["plan_id"],))
