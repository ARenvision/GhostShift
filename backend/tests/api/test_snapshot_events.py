"""API tests for task 15.3: snapshot and event-cursor endpoints (Requirements 11.16, 11.17, 27.1, 27.2, 17.8)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from ghostshift.api.main import create_app
from ghostshift.persistence.db import connect

from .test_plans_config_history import StubProvider, assert_error, create
from .test_runs import post


@pytest.fixture()
def db_path(tmp_path):
    return tmp_path / "snap.sqlite3"


@pytest.fixture()
def client(db_path):
    with TestClient(create_app(db_path, StubProvider())) as c:
        yield c


def paused_at(client, db_path, event_index: int = 100) -> tuple[str, int, int]:
    """A paused run with a known committed position, for testing endpoint behavior.

    Writes committed ``clock_ticks``/``event_cursor`` directly to the run row so the
    snapshot and events endpoints can be checked against a fixed position. It does not
    exercise the RunClock progress-commit mechanism (covered by the services tests).
    """
    run_id = create(client)["run_id"]
    assert post(client, run_id, "start").status_code == 200
    assert post(client, run_id, "pause").status_code == 200
    conn = connect(db_path)
    try:
        tick = conn.execute(
            "SELECT time_ticks FROM run_event WHERE run_id=? ORDER BY seq LIMIT 1 OFFSET ?",
            (run_id, event_index),
        ).fetchone()[0]
        cursor = conn.execute(
            "SELECT MAX(seq) FROM run_event WHERE run_id=? AND time_ticks<=?", (run_id, tick)
        ).fetchone()[0]
        conn.execute(
            "UPDATE run SET clock_ticks=?, event_cursor=? WHERE id=?", (tick, cursor, run_id)
        )
        conn.commit()
    finally:
        conn.close()
    return run_id, tick, cursor


TOP_KEYS = {
    "run_id", "state", "epoch", "sample_id", "clock_ticks", "event_cursor", "speed",
    "counters", "line", "queue", "workers", "recent_events",
}
COUNTER_KEYS = {
    "awaiting_inspection", "accepted", "queued", "in_service", "processed",
    "defects_detected", "corrections_completed", "interruptions_started", "by_category",
}
LINE_KEYS = {"mode", "interruption_event_id"}
WORKER_KEYS = {"worker_id", "package_id", "start_ticks", "duration_ticks"}
EVENT_KEYS = {
    "seq", "time_ticks", "phase", "kind", "package_id", "worker_id", "interruption_event_id",
    "category",
}


def assert_public_shape(snap: dict) -> None:
    assert set(snap) == TOP_KEYS
    assert set(snap["counters"]) == COUNTER_KEYS
    assert list(snap["counters"]["by_category"]) == [str(i) for i in range(1, 9)]
    assert set(snap["line"]) == LINE_KEYS
    assert isinstance(snap["queue"], list)
    assert all(isinstance(p, int) for p in snap["queue"])
    assert all(set(w) == WORKER_KEYS for w in snap["workers"])
    assert snap["recent_events"] and all(set(e) == EVENT_KEYS for e in snap["recent_events"])


def assert_revealed_only(text: str) -> None:
    for forbidden in ("root_seed", "realization_hash", "t_finish", "T_finish", "summary"):
        assert forbidden not in text


# ------------------------------------------------------------------ snapshot


def test_planned_run_has_no_snapshot_or_events(client) -> None:
    run_id = create(client)["run_id"]
    assert client.get(f"/api/runs/{run_id}/snapshot").json() is None
    body = client.get(f"/api/runs/{run_id}/events").json()
    assert body["events"] == [] and body["event_cursor"] == 0 and body["has_more"] is False
    err = assert_error(client.get(f"/api/runs/{run_id}/events", params={"after": 1}), 409, "CURSOR_AHEAD")
    assert err["details"]["snapshot"] is None


def test_unknown_run(client) -> None:
    assert_error(client.get("/api/runs/nope/snapshot"), 404, "RUN_NOT_FOUND")
    assert_error(client.get("/api/runs/nope/events"), 404, "RUN_NOT_FOUND")


def test_running_snapshot_is_committed_and_consistent(client) -> None:
    run_id = create(client)["run_id"]
    post(client, run_id, "start")
    resp = client.get(f"/api/runs/{run_id}/snapshot")
    assert resp.status_code == 200
    snap = resp.json()
    assert snap["state"] == "running" and snap["run_id"] == run_id
    c = snap["counters"]
    assert c["awaiting_inspection"] + c["accepted"] + c["queued"] + c["in_service"] == 5000
    assert all(e["seq"] <= snap["event_cursor"] for e in snap["recent_events"])
    assert all(e["time_ticks"] <= snap["clock_ticks"] for e in snap["recent_events"])
    assert set(snap) == TOP_KEYS
    assert set(c) == COUNTER_KEYS
    assert list(c["by_category"]) == [str(i) for i in range(1, 9)]
    assert set(snap["line"]) == LINE_KEYS
    assert all(set(e) == EVENT_KEYS for e in snap["recent_events"])
    assert all(set(w) == WORKER_KEYS for w in snap["workers"])
    assert_revealed_only(resp.text)


def test_paused_snapshot_at_committed_position(client, db_path) -> None:
    run_id, tick, cursor = paused_at(client, db_path)
    resp = client.get(f"/api/runs/{run_id}/snapshot")
    snap = resp.json()
    assert snap["state"] == "paused"
    assert snap["clock_ticks"] == tick and snap["event_cursor"] == cursor
    assert snap["recent_events"][-1]["seq"] == cursor
    assert snap["counters"]["processed"] > 0
    assert_public_shape(snap)
    assert client.get(f"/api/runs/{run_id}").json()["snapshot"] == snap
    assert_revealed_only(resp.text)


# -------------------------------------------------------------------- events


def test_events_filtered_by_after_and_cursor(client, db_path) -> None:
    run_id, tick, cursor = paused_at(client, db_path)
    body = client.get(f"/api/runs/{run_id}/events").json()
    seqs = [e["seq"] for e in body["events"]]
    assert seqs == list(range(1, cursor + 1))
    assert body["event_cursor"] == cursor and body["clock_ticks"] == tick
    assert all(e["time_ticks"] <= tick for e in body["events"])
    assert_revealed_only(str(body))

    tail = client.get(f"/api/runs/{run_id}/events", params={"after": cursor - 5}).json()
    assert [e["seq"] for e in tail["events"]] == list(range(cursor - 4, cursor + 1))

    assert client.get(f"/api/runs/{run_id}/events", params={"after": cursor}).json()["events"] == []


def test_events_limit_and_has_more(client, db_path) -> None:
    run_id, _, cursor = paused_at(client, db_path)
    body = client.get(f"/api/runs/{run_id}/events", params={"after": 0, "limit": 10}).json()
    assert [e["seq"] for e in body["events"]] == list(range(1, 11))
    assert body["has_more"] is True
    assert_error(client.get(f"/api/runs/{run_id}/events", params={"after": -1}), 422, "VALIDATION_ERROR")


def test_cursor_ahead_returns_409_with_snapshot(client, db_path) -> None:
    run_id, tick, cursor = paused_at(client, db_path)
    err = assert_error(
        client.get(f"/api/runs/{run_id}/events", params={"after": cursor + 1}), 409, "CURSOR_AHEAD"
    )
    snap = err["details"]["snapshot"]
    assert snap == client.get(f"/api/runs/{run_id}/snapshot").json()
    assert_public_shape(snap)
    assert set(snap) == set(client.get(f"/api/runs/{run_id}/snapshot").json())
    assert snap["event_cursor"] == cursor and snap["clock_ticks"] == tick
    assert_revealed_only(str(err))


# ------------------------------------------------------------------ category


def test_defect_events_carry_db_category_and_others_null(client, db_path) -> None:
    run_id, _, cursor = paused_at(client, db_path, event_index=600)
    events = client.get(f"/api/runs/{run_id}/events").json()["events"]
    recent = client.get(f"/api/runs/{run_id}/snapshot").json()["recent_events"]
    conn = connect(db_path)
    try:
        db_cat = {
            r[0]: r[1]
            for r in conn.execute("SELECT package_id, category FROM package WHERE run_id=?", (run_id,))
        }
    finally:
        conn.close()
    for batch in (events, recent):
        defects = [e for e in batch if e["kind"] == "defect_detected"]
        assert defects
        for e in defects:
            assert e["category"] in range(1, 9)
            assert e["category"] == db_cat[e["package_id"]]
        assert all(e["category"] is None for e in batch if e["kind"] != "defect_detected")
