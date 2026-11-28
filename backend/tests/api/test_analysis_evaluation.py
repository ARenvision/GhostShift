"""API tests for task 15.5: summary, staffing, replay, evaluation, walk-forward."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from ghostshift.api.main import create_app
from ghostshift.persistence.db import connect
from ghostshift.services.analysis import NOT_PRODUCTION_LABEL

from .test_plans_config_history import StubProvider, assert_error, create
from .test_runs import post


@pytest.fixture()
def db_path(tmp_path):
    return tmp_path / "analysis.sqlite3"


@pytest.fixture()
def client(db_path):
    with TestClient(create_app(db_path, StubProvider())) as c:
        yield c


def completed_run(client) -> str:
    run_id = create(client)["run_id"]
    assert post(client, run_id, "start").status_code == 200
    resp = post(client, run_id, "finish")
    assert resp.status_code == 200 and resp.json()["state"] == "completed"
    return run_id


def table_counts(db_path) -> dict[str, int]:
    conn = connect(db_path)
    try:
        return {
            t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            for t in ("run", "run_summary", "plan", "forecast", "forecast_value")
        }
    finally:
        conn.close()


def whatif_rows(db_path, run_id):
    conn = connect(db_path)
    try:
        return [
            dict(r)
            for r in conn.execute("SELECT * FROM whatif_result WHERE run_id=?", (run_id,))
        ]
    finally:
        conn.close()


# ------------------------------------------------------------ summary, staffing


def test_summary_and_staffing_409_before_completion(client) -> None:
    run_id = create(client)["run_id"]
    for path in ("summary", "staffing"):
        resp = client.get(f"/api/runs/{run_id}/{path}")
        assert_error(resp, 409, "RUN_NOT_COMPLETED")
    post(client, run_id, "start")
    for path in ("summary", "staffing"):
        body = assert_error(client.get(f"/api/runs/{run_id}/{path}"), 409, "RUN_NOT_COMPLETED")
        assert "t_finish_ticks" not in str(body)


def test_unknown_run_is_404(client) -> None:
    assert_error(client.get("/api/runs/nope/summary"), 404, "RUN_NOT_FOUND")
    assert_error(client.get("/api/runs/nope/staffing"), 404, "RUN_NOT_FOUND")


def test_summary_after_finish(client) -> None:
    run_id = completed_run(client)
    resp = client.get(f"/api/runs/{run_id}/summary")
    assert resp.status_code == 200
    body = resp.json()
    assert body["run_id"] == run_id
    assert body["labor_label"] == "modeled assigned employee-hours"
    assert body["t_finish_ticks"] > 0
    assert body["finish_min"]["denominator"] * 600 > 0
    assert body["plan_comparison"]["actual"]["defect_count"] == body["defect_count"]
    assert "root_seed" not in resp.text and "realization_hash" not in resp.text


def test_staffing_after_finish(client) -> None:
    run_id = completed_run(client)
    resp = client.get(f"/api/runs/{run_id}/staffing")
    assert resp.status_code == 200
    body = resp.json()
    assert body["run_id"] == run_id
    assert body["labor_label"] == "modeled assigned employee-hours"
    assert {"constraint_kind", "min_workers", "capacity_reference", "analysis"} <= set(body)
    assert "plan_vs_actual" in body["analysis"]


# ------------------------------------------------------------ replay


def test_replay_requires_completion(client) -> None:
    run_id = create(client)["run_id"]
    assert_error(post(client, run_id, "replay"), 409, "RUN_NOT_COMPLETED")


def test_replay_labeled_and_isolated(client, db_path) -> None:
    run_id = completed_run(client)
    before = table_counts(db_path)
    history_before = client.get("/api/history").json()
    summary_before = client.get(f"/api/runs/{run_id}/summary").json()

    resp = post(client, run_id, "replay")
    assert resp.status_code == 200
    body = resp.json()
    assert body["label"] == NOT_PRODUCTION_LABEL
    assert body["matches_original"] is True

    rows = whatif_rows(db_path, run_id)
    assert [r["kind"] for r in rows] == ["replay"]
    assert NOT_PRODUCTION_LABEL in rows[0]["result_json"]
    assert table_counts(db_path) == before
    assert client.get("/api/history").json() == history_before
    assert client.get(f"/api/runs/{run_id}/summary").json() == summary_before


# ------------------------------------------------------------ evaluation


def test_evaluation_bounded_default_and_raw(client) -> None:
    completed_run(client)
    default = client.get("/api/evaluation")
    assert default.status_code == 200
    bounded = client.get("/api/evaluation", params={"basis": "bounded"}).json()
    raw = client.get("/api/evaluation", params={"basis": "raw"}).json()
    assert default.json() == bounded
    assert bounded["basis"] == "bounded" and bounded["primary"] is True
    assert raw["basis"] == "raw" and raw["primary"] is False
    assert "not the primary evaluation" in raw["label"]
    assert bounded["target_run_ids"] == raw["target_run_ids"]


def test_evaluation_invalid_basis_is_422(client) -> None:
    assert_error(client.get("/api/evaluation", params={"basis": "other"}), 422, "VALIDATION_ERROR")


def test_walk_forward_on_separate_path(client, db_path) -> None:
    completed_run(client)
    before = table_counts(db_path)
    resp = client.get("/api/evaluation/walk-forward")
    assert resp.status_code == 200
    body = resp.json()
    assert body["retrospective"] is True and body["live"] is False
    assert "walk-forward" in body["label"]
    assert "basis" not in body
    assert table_counts(db_path) == before
    assert_error(
        client.get("/api/evaluation/walk-forward", params={"window": 1}), 422, "VALIDATION_ERROR"
    )


# ------------------------------------------------------------ plan-vs-actual variance (18.12)


def _exact(v):
    from fractions import Fraction

    return Fraction(v["numerator"], v["denominator"]) if isinstance(v, dict) else Fraction(v)


def test_summary_variance_is_actual_minus_target_exactly(client) -> None:
    run_id = completed_run(client)
    pc = client.get(f"/api/runs/{run_id}/summary").json()["plan_comparison"]
    assert set(pc["variance"]) == set(pc["actual"]) & set(pc["target_values"])
    assert pc["variance"]
    for k, v in pc["variance"].items():
        assert _exact(v) == _exact(pc["actual"][k]) - _exact(pc["target_values"][k])
        if k == "defect_count":
            assert isinstance(v, int) or isinstance(v, dict)
        else:
            assert set(v) == {"numerator", "denominator"}


def test_plan_variance_sign_zero_and_missing() -> None:
    from ghostshift.api.routers.analysis import plan_variance

    pc = {
        "plan_id": "p",
        "basis": "entered",
        "target_values": {
            "defect_count": 10.0,
            "finish_min": 400.0,
            "full_stop_min": 5.5,
            "slowdown_loss_min": 3.0,
        },
        "actual": {
            "defect_count": 13,
            "finish_min": {"numerator": 2401, "denominator": 6},  # 400 1/6
            "full_stop_min": {"numerator": 11, "denominator": 2},  # equals target
            "correction_effort_min": {"numerator": 7, "denominator": 1},  # no target
        },
    }
    out = plan_variance(pc)
    assert out["variance"] == {
        "defect_count": 3,
        "finish_min": {"numerator": 1, "denominator": 6},
        "full_stop_min": {"numerator": 0, "denominator": 1},
    }
    assert "slowdown_loss_min" not in out["variance"]  # no actual
    assert "correction_effort_min" not in out["variance"]  # no target
    neg = plan_variance({**pc, "actual": {"defect_count": 4}})
    assert neg["variance"] == {"defect_count": -6}
    assert plan_variance(None) is None
