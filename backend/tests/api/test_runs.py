"""API tests for task 15.2: run lifecycle endpoints and their 409 codes."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from ghostshift.api.main import create_app
from ghostshift.persistence.db import connect

from .test_plans_config_history import (
    StubProvider,
    assert_error,
    complete_comparable_run,
    config_snapshot_id,
    create,
)


@pytest.fixture()
def db_path(tmp_path):
    return tmp_path / "runs.sqlite3"


@pytest.fixture()
def client(db_path):
    with TestClient(create_app(db_path, StubProvider())) as c:
        yield c


def new_run(client) -> str:
    return create(client)["run_id"]


def post(client, run_id, action, **kw):
    return client.post(f"/api/runs/{run_id}/{action}", **kw)


def started(client) -> str:
    run_id = new_run(client)
    assert post(client, run_id, "start").status_code == 200
    return run_id


def run_row(db_path, run_id):
    conn = connect(db_path)
    try:
        return dict(conn.execute("SELECT * FROM run WHERE id=?", (run_id,)).fetchone())
    finally:
        conn.close()


def count(db_path, table, run_id) -> int:
    conn = connect(db_path)
    try:
        return conn.execute(f"SELECT COUNT(*) FROM {table} WHERE run_id=?", (run_id,)).fetchone()[0]
    finally:
        conn.close()


# ------------------------------------------------------------------ start


def test_planned_run_view_and_lists(client) -> None:
    run_id = new_run(client)
    body = client.get(f"/api/runs/{run_id}").json()
    assert body["state"] == "planned" and body["snapshot"] is None
    assert client.get("/api/runs/active").json() is None
    assert [r["run_id"] for r in client.get("/api/runs").json()["runs"]] == [run_id]
    assert client.get("/api/runs", params={"state": "running"}).json()["runs"] == []


def test_start_returns_running_without_secrets(client, db_path) -> None:
    run_id = new_run(client)
    resp = post(client, run_id, "start")
    assert resp.status_code == 200
    body = resp.json()
    assert body["state"] == "running" and body["snapshot"]["run_id"] == run_id
    assert "root_seed" not in resp.text and "realization_hash" not in resp.text
    assert body["snapshot"]["counters"]["processed"] == 0
    assert client.get("/api/runs/active").json()["run_id"] == run_id
    assert count(db_path, "run_event", run_id) > 0


def test_unknown_run(client) -> None:
    assert_error(client.get("/api/runs/nope"), 404, "RUN_NOT_FOUND")
    assert_error(post(client, "nope", "start"), 404, "RUN_NOT_FOUND")


def test_already_started(client) -> None:
    run_id = started(client)
    assert_error(post(client, run_id, "start"), 409, "ALREADY_STARTED")


def test_active_run_exists(client, db_path) -> None:
    first = started(client)
    second = new_run(client)
    body = assert_error(post(client, second, "start"), 409, "ACTIVE_RUN_EXISTS")
    assert body["details"]["active_run_id"] == first
    assert count(db_path, "run_event", second) == 0
    assert run_row(db_path, second)["state"] == "planned"


def test_stale_forecast(client, db_path) -> None:
    run_id = new_run(client)
    complete_comparable_run(db_path, config_snapshot_id(db_path))
    assert_error(post(client, run_id, "start"), 409, "STALE_FORECAST")
    assert run_row(db_path, run_id)["state"] == "planned"
    assert count(db_path, "run_event", run_id) == 0


def test_start_cancelled_is_illegal(client) -> None:
    run_id = new_run(client)
    assert post(client, run_id, "cancel").json()["state"] == "cancelled"
    assert_error(post(client, run_id, "start"), 409, "ILLEGAL_TRANSITION")


# ------------------------------------------------- pause / resume / cancel


def test_pause_resume_cycle_frees_nothing(client) -> None:
    run_id = started(client)
    assert post(client, run_id, "pause").json()["state"] == "paused"
    assert client.get("/api/runs/active").json()["state"] == "paused"
    assert post(client, run_id, "resume").json()["state"] == "running"


def test_illegal_transitions(client) -> None:
    planned = new_run(client)
    assert_error(post(client, planned, "pause"), 409, "ILLEGAL_TRANSITION")
    assert_error(post(client, planned, "resume"), 409, "ILLEGAL_TRANSITION")
    assert_error(post(client, planned, "finish"), 409, "ILLEGAL_TRANSITION")

    run_id = started(client)
    assert_error(post(client, run_id, "resume"), 409, "ILLEGAL_TRANSITION")
    post(client, run_id, "pause")
    assert_error(post(client, run_id, "pause"), 409, "ILLEGAL_TRANSITION")
    assert_error(post(client, run_id, "finish"), 409, "ILLEGAL_TRANSITION")


def test_cancel_from_planned_running_paused(client, db_path) -> None:
    planned = new_run(client)
    assert post(client, planned, "cancel").json()["state"] == "cancelled"

    run_id = new_run(client)
    post(client, run_id, "start")
    events = count(db_path, "run_event", run_id)
    assert post(client, run_id, "cancel").json()["state"] == "cancelled"
    assert client.get("/api/runs/active").json() is None
    assert count(db_path, "run_event", run_id) == events  # timeline rows untouched
    assert_error(post(client, run_id, "cancel"), 409, "ILLEGAL_TRANSITION")

    paused = started(client)  # the slot is free again
    post(client, paused, "pause")
    assert post(client, paused, "cancel").json()["state"] == "cancelled"


# ------------------------------------------------------------------ finish


def test_finish_completes_run_and_frees_slot(client, db_path) -> None:
    run_id = started(client)
    body = post(client, run_id, "finish").json()
    assert body["state"] == "completed" and body["completed_at"]
    row = run_row(db_path, run_id)
    assert row["clock_ticks"] > 0 and row["event_cursor"] > 0
    assert client.get("/api/runs/active").json() is None
    assert post(client, run_id, "playback", json={"speed": 2}).status_code == 409


# ---------------------------------------------------------------- playback


def test_playback_changes_only_speed(client, db_path) -> None:
    run_id = started(client)
    post(client, run_id, "pause")  # no clock samples while paused
    before = run_row(db_path, run_id)
    events = count(db_path, "run_event", run_id)

    resp = post(client, run_id, "playback", json={"speed": 8})
    assert resp.status_code == 200 and resp.json()["playback_speed"] == 8

    after = run_row(db_path, run_id)
    changed = {k for k in before if before[k] != after[k]}
    assert changed == {"playback_speed"}
    assert after["realization_hash"] == before["realization_hash"]
    assert count(db_path, "run_event", run_id) == events


def test_playback_while_running_keeps_realization(client, db_path) -> None:
    run_id = started(client)
    before = run_row(db_path, run_id)
    assert post(client, run_id, "playback", json={"speed": 16}).json()["playback_speed"] == 16
    after = run_row(db_path, run_id)
    assert after["realization_hash"] == before["realization_hash"]
    assert after["root_seed"] == before["root_seed"]
    assert after["state"] == "running" and after["playback_speed"] == 16


@pytest.mark.parametrize("body", [{"speed": 3}, {"speed": 0}, {}, {"speed": 2, "x": 1}])
def test_playback_rejects_bad_body(client, body) -> None:
    run_id = started(client)
    assert_error(post(client, run_id, "playback", json=body), 422, "VALIDATION_ERROR")
