"""First-run Planning workflow from an empty history, with the real forecasters.

Covers the correction made before Milestone 1 acceptance: with no comparable runs only
entered targets can start the first simulation; Baseline becomes available at 1 run and
Neural at 5; target provenance is reported by the plan view.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ghostshift.api.main import create_app

from .test_plans_config_history import assert_error
from .test_runs import post

ROOT = Path(__file__).resolve().parents[3]
TARGETS = {
    "defect_count": 150.0,
    "correction_effort_min": 525.0,
    "full_stop_min": 10.0,
    "slowdown_loss_min": 5.0,
    "finish_min": 470.0,
}


@pytest.fixture()
def client(tmp_path):
    with TestClient(create_app(tmp_path / "first.sqlite3")) as c:
        yield c


def entered_plan(client) -> dict:
    body = {"window_length": 5, "basis": "entered", "target_values": TARGETS}
    resp = client.post("/api/plans", json=body)
    assert resp.status_code == 201, resp.text
    return resp.json()


def complete(client, run_id: str) -> None:
    assert post(client, run_id, "start").status_code == 200
    resp = post(client, run_id, "finish")
    assert resp.status_code == 200 and resp.json()["state"] == "completed"


def statuses(plan: dict) -> dict:
    return {f["method"]: (f["status"], f["unavailable_reason"]) for f in plan["forecasts"]}


def used_count(client) -> int:
    return client.get("/api/history", params={"window": 5}).json()["used_count"]


def test_config_states_forecast_requirements(client) -> None:
    body = client.get("/api/config").json()
    assert body["forecast_requirements"] == {"baseline_min_runs": 1, "neural_min_runs": 5}


def test_empty_history_needs_entered_targets_then_forecasts_become_available(client) -> None:
    assert used_count(client) == 0
    for basis in ("baseline", "neural"):
        resp = client.post("/api/plans", json={"window_length": 5, "basis": basis})
        assert_error(resp, 409, "BASIS_UNAVAILABLE")
    assert client.get("/api/runs").json()["runs"] == []  # rejected requests wrote nothing

    first = entered_plan(client)
    assert first["basis"] == "entered" and first["target_values"] == TARGETS
    assert first["run_origin"] == "interactive"
    assert first["target_origin"] == "stored" and first["initial_target_origin"] == "stored"
    assert statuses(first) == {
        "neural": ("unavailable", "insufficient_history"),
        "baseline": ("unavailable", "no eligible runs in the history window"),
    }
    first_id = first["run_id"]
    complete(client, first_id)

    history = client.get("/api/history", params={"window": 5}).json()
    assert history["used_count"] == 1 and history["run_ids"] == [first_id]
    summary = client.get(f"/api/runs/{first_id}/summary").json()
    assert summary["plan_comparison"]["target_values"] == TARGETS

    # One comparable run: Baseline is available, Neural is not.
    resp = client.post("/api/plans", json={"window_length": 5, "basis": "baseline"})
    assert resp.status_code == 201, resp.text
    second = resp.json()
    assert second["target_origin"] == "forecast" and second["eligible_count"] == 1
    assert statuses(second)["baseline"] == ("available", None)
    assert statuses(second)["neural"] == ("unavailable", "insufficient_history")
    resp = client.post("/api/plans", json={"window_length": 5, "basis": "neural"})
    assert_error(resp, 409, "BASIS_UNAVAILABLE")
    complete(client, second["run_id"])

    # Two to four comparable runs: Neural stays unavailable.
    for expected in (2, 3, 4):
        plan = entered_plan(client)
        assert plan["eligible_count"] == expected
        assert statuses(plan)["neural"] == ("unavailable", "insufficient_history")
        assert statuses(plan)["baseline"] == ("available", None)
        complete(client, plan["run_id"])

    # Five comparable runs: Neural is available from the backend.
    assert used_count(client) == 5
    resp = client.post("/api/plans", json={"window_length": 5, "basis": "neural"})
    assert resp.status_code == 201, resp.text
    fifth = resp.json()
    assert fifth["target_origin"] == "forecast" and fifth["eligible_count"] == 5
    assert statuses(fifth)["neural"] == ("available", None)


def test_script_generated_targets_are_labeled(tmp_path) -> None:
    spec = importlib.util.spec_from_file_location(
        "generate_production_history_first_run", ROOT / "scripts" / "generate_production_history.py"
    )
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    db = tmp_path / "generated.sqlite3"
    assert gen.main(["--db", str(db), "--count", "2", "--seed-base", "3"], venv_check=False) == 0
    with TestClient(create_app(db)) as c:
        plan_ids = [r["plan_id"] for r in c.get("/api/runs").json()["runs"]]
        views = [c.get(f"/api/plans/{pid}").json() for pid in plan_ids]
    assert all(v["run_origin"] == "generated" for v in views)
    # Run 1 had no history (script nominal targets); run 2 used the Baseline prediction.
    assert sorted((v["basis"], v["target_origin"]) for v in views) == [
        ("baseline", "forecast"),
        ("entered", "script_generated"),
    ]
