"""API tests for task 15.1: health, config, history, plans, error body, 422 on extras."""

from __future__ import annotations

import itertools

import pytest
from fastapi.testclient import TestClient

from ghostshift.api.main import create_app
from ghostshift.persistence.db import connect
from ghostshift.services import plans as plans_mod
from ghostshift.services.plans import ForecastPair, ForecastRecord, ForecastValue
from ghostshift.services.runs import RunService

_n = itertools.count(1)
OUTCOMES = list(plans_mod.OUTCOMES)


class StubProvider:
    """Test-only provider: baseline available, neural unavailable."""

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
def db_path(tmp_path):
    return tmp_path / "api.sqlite3"


@pytest.fixture()
def client(db_path):
    with TestClient(create_app(db_path, StubProvider())) as c:
        yield c


def config_snapshot_id(db_path) -> str:
    conn = connect(db_path)
    try:
        return conn.execute("SELECT id FROM config_snapshot").fetchone()["id"]
    finally:
        conn.close()


def complete_comparable_run(db_path, config_id: str) -> str:
    conn = connect(db_path)
    try:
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
    finally:
        conn.close()


def assert_error(resp, status: int, code: str) -> dict:
    assert resp.status_code == status, resp.text
    body = resp.json()
    assert set(body) == {"code", "message", "details"}
    assert body["code"] == code
    assert isinstance(body["message"], str) and isinstance(body["details"], dict)
    return body


def create(client, window=5, basis="baseline"):
    resp = client.post("/api/plans", json={"window_length": window, "basis": basis})
    assert resp.status_code == 201, resp.text
    return resp.json()


# ------------------------------------------------------------ health, config


def test_health(client) -> None:
    assert client.get("/api/health").json() == {"status": "ok"}


def test_config_is_fixed_and_read_only(client) -> None:
    body = client.get("/api/config").json()
    s = body["scenario"]
    assert s["package_count"] == 5000 and s["shift_ticks"] == 288_000
    assert s["ideal_line_ticks"] == 240_000
    assert s["line_operators"] == 2 and s["correction_workers"] == 1  # PD-1
    assert body["engine_version"] and body["distributions_text"]
    assert body["labor_label"] == "modeled assigned employee-hours"
    assert client.post("/api/config", json={}).status_code == 405


def test_unknown_route_uses_error_body(client) -> None:
    assert_error(client.get("/api/nope"), 404, "NOT_FOUND")


# ------------------------------------------------------------------- history


def test_history_used_count_and_window_range(client, db_path) -> None:
    body = client.get("/api/history", params={"window": 5}).json()
    assert body["window_length"] == 5 and body["used_count"] == 0 and body["runs"] == []

    create(client)  # creates the config snapshot the history runs reference
    config_id = config_snapshot_id(db_path)
    ids = [complete_comparable_run(db_path, config_id) for _ in range(7)]

    body = client.get("/api/history", params={"window": 5}).json()
    assert body["used_count"] == 5 and body["run_ids"] == ids[2:]
    body = client.get("/api/history", params={"window": 20}).json()
    assert body["used_count"] == 7 and len(body["runs"]) == 7
    assert body["runs"][0]["finish_min"] == pytest.approx(200 / 600)

    for bad in (4, 21):
        assert_error(client.get("/api/history", params={"window": bad}), 422, "VALIDATION_ERROR")


# --------------------------------------------------------------------- plans


def test_create_and_get_plan(client) -> None:
    created = create(client)
    assert created["run_state"] == "planned"
    assert created["stale"] is False and created["frozen"] is False
    assert created["basis"] == "baseline" and created["target_values"]["defect_count"] == 2.0
    methods = {f["method"]: f for f in created["forecasts"]}
    assert methods["neural"]["status"] == "unavailable"
    assert methods["baseline"]["status"] == "available" and len(methods["baseline"]["values"]) == 5

    got = client.get(f"/api/plans/{created['plan_id']}").json()
    assert got == created


def test_get_unknown_plan(client) -> None:
    assert_error(client.get("/api/plans/missing"), 404, "PLAN_NOT_FOUND")


def test_changes_append_and_basis_unavailable(client) -> None:
    plan_id = create(client)["plan_id"]
    entered = {o: 3.5 for o in OUTCOMES}
    resp = client.post(f"/api/plans/{plan_id}/changes", json={"target_values": entered})
    assert resp.status_code == 200
    body = resp.json()
    assert body["basis"] == "entered" and body["target_values"] == entered
    assert {c["field"] for c in body["changes"]} == {"basis", "target_values"}
    assert body["initial_basis"] == "baseline"

    assert_error(
        client.post(f"/api/plans/{plan_id}/changes", json={"basis": "neural"}),
        409, "BASIS_UNAVAILABLE",
    )
    assert_error(
        client.post(f"/api/plans/{plan_id}/changes", json={"target_values": {"x": 1.0}}),
        422, "INVALID_TARGET",
    )


def test_stale_then_refresh_supersedes_older_run(client, db_path) -> None:
    first = create(client)
    config_id = config_snapshot_id(db_path)
    complete_comparable_run(db_path, config_id)

    assert client.get(f"/api/plans/{first['plan_id']}").json()["stale"] is True
    resp = client.post(f"/api/plans/{first['plan_id']}/refresh")
    assert resp.status_code == 201
    new = resp.json()
    assert new["plan_id"] != first["plan_id"] and new["stale"] is False
    assert new["eligible_count"] == 1

    old = client.get(f"/api/plans/{first['plan_id']}").json()
    assert old["run_state"] == "cancelled" and old["frozen"] is True
    assert len(old["forecasts"]) == 2  # older forecasts stay archived
    assert_error(client.post(f"/api/plans/{first['plan_id']}/refresh"), 409, "NOT_PLANNED")


def test_started_plan_is_frozen(client, db_path) -> None:
    created = create(client)
    conn = connect(db_path)
    try:
        RunService(conn, seed_source=lambda: 12345).start(created["run_id"])
    finally:
        conn.close()

    got = client.get(f"/api/plans/{created['plan_id']}").json()
    assert got["frozen"] is True and got["run_state"] == "running"
    body = assert_error(
        client.post(f"/api/plans/{created['plan_id']}/changes", json={"basis": "baseline"}),
        409, "PLAN_FROZEN",
    )
    assert body["message"]
    after = client.get(f"/api/plans/{created['plan_id']}").json()
    assert after["changes"] == got["changes"] == []


def test_startup_recovers_running_run(db_path) -> None:
    with TestClient(create_app(db_path, StubProvider())) as c:
        created = create(c)
    conn = connect(db_path)
    try:
        RunService(conn, seed_source=lambda: 777).start(created["run_id"])
    finally:
        conn.close()
    with TestClient(create_app(db_path, StubProvider())) as c:
        assert c.get(f"/api/plans/{created['plan_id']}").json()["run_state"] == "paused"


# --------------------------------------------------------- input restriction


@pytest.mark.parametrize(
    "extra",
    [{"scenario": "stress"}, {"package_count": 100}, {"defect_range": [1, 2]},
     {"duration_range": [1, 2]}],
)
def test_extra_fields_are_rejected(client, extra) -> None:
    body = {"window_length": 5, "basis": "baseline", **extra}
    assert_error(client.post("/api/plans", json=body), 422, "VALIDATION_ERROR")
    plan_id = create(client)["plan_id"]
    assert_error(
        client.post(f"/api/plans/{plan_id}/changes", json={"basis": "baseline", **extra}),
        422, "VALIDATION_ERROR",
    )


@pytest.mark.parametrize(
    "body",
    [{"window_length": 4, "basis": "baseline"}, {"window_length": 21, "basis": "baseline"},
     {"window_length": 5.5, "basis": "baseline"}, {"window_length": 5, "basis": "other"}],
)
def test_invalid_plan_requests(client, body) -> None:
    assert_error(client.post("/api/plans", json=body), 422, "VALIDATION_ERROR")
