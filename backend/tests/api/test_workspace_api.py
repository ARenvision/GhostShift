"""Workspace API on temporary databases (task 22.10, DDR-18). Never touches the owner's database."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from ghostshift.api.main import create_app

TARGETS = {"defect_count": 150, "correction_effort_min": 525, "full_stop_min": 0, "slowdown_loss_min": 0, "finish_min": 470}


@pytest.fixture()
def client(tmp_path):
    with TestClient(create_app(tmp_path / "ws" / "app.sqlite3")) as c:
        yield c


def new_plan(c) -> dict:
    r = c.post("/api/plans", json={"window_length": 5, "basis": "entered", "target_values": TARGETS})
    assert r.status_code == 201, r.text
    return r.json()


def completed_run(c) -> str:
    run_id = new_plan(c)["run_id"]
    assert c.post(f"/api/runs/{run_id}/start").status_code == 200
    assert c.post(f"/api/runs/{run_id}/finish").status_code == 200
    return run_id


def test_fresh_start_then_restore_through_the_api(client) -> None:
    run_id = completed_run(client)
    status = client.get("/api/workspace").json()
    assert status["can_switch"] is True and status["current"]["completed_runs"] == 1 and status["archives"] == []

    r = client.post("/api/workspace/fresh")
    assert r.status_code == 200, r.text
    archived = r.json()["archived"]["archive_id"]
    assert client.get("/api/runs").json()["runs"] == []
    assert client.get("/api/history?window=5").json()["used_count"] == 0
    assert client.get("/api/evaluation").json()["n_scored"] == 0
    assert client.get(f"/api/runs/{run_id}/summary").status_code == 404

    r = client.post("/api/workspace/restore", json={"archive_id": archived})
    assert r.status_code == 200, r.text
    assert client.get(f"/api/runs/{run_id}/summary").status_code == 200
    assert client.get("/api/history?window=5").json()["used_count"] == 1
    assert len(client.get("/api/workspace").json()["archives"]) == 2


@pytest.mark.parametrize("pause", [False, True])
def test_running_or_paused_run_is_refused_with_an_explanation(client, pause) -> None:
    run_id = new_plan(client)["run_id"]
    assert client.post(f"/api/runs/{run_id}/start").status_code == 200
    if pause:
        assert client.post(f"/api/runs/{run_id}/pause").status_code == 200
    status = client.get("/api/workspace").json()
    assert status["can_switch"] is False and "cancel" in status["blocked_reason"]
    r = client.post("/api/workspace/fresh")
    assert r.status_code == 409 and r.json()["code"] == "WORKSPACE_BUSY"
    assert client.get(f"/api/runs/{run_id}").json()["state"] == ("paused" if pause else "running")
    assert client.get("/api/workspace").json()["archives"] == []
    if pause:
        client.post(f"/api/runs/{run_id}/resume")
    client.post(f"/api/runs/{run_id}/finish")


def test_mutating_requests_are_refused_while_the_gate_is_held(client) -> None:
    gate = client.app.state.workspace_gate
    with gate.exclusive(timeout=1):
        r = client.post("/api/plans", json={"window_length": 5, "basis": "entered", "target_values": TARGETS})
        assert r.status_code == 409 and r.json()["code"] == "WORKSPACE_SWITCHING"
        assert client.get("/api/history?window=5").status_code == 200  # reads are not gated
        assert client.get("/api/workspace").json()["can_switch"] is False
    assert client.get("/api/runs").json()["runs"] == []
    new_plan(client)  # allowed again


def test_unknown_archive_is_404(client) -> None:
    r = client.post("/api/workspace/restore", json={"archive_id": "../ghostshift"})
    assert r.status_code == 404 and r.json()["code"] == "ARCHIVE_NOT_FOUND"
