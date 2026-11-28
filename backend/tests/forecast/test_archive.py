"""Forecast_Archive tests (task 13.6): Requirements 15.1, 15.2, 10.5, 10.6, 10.17, 13.10."""

from __future__ import annotations

import itertools
import json

import pytest

from ghostshift.forecast.provider import RealForecastProvider
from ghostshift.persistence.db import connect
from ghostshift.services import plans as plans_mod
from ghostshift.services.plans import PlanService

_n = itertools.count(1)
ENTERED = {o: 1.0 for o in plans_mod.OUTCOMES}


@pytest.fixture()
def conn(tmp_path):
    c = connect(tmp_path / "archive.sqlite3")
    yield c
    c.close()


@pytest.fixture()
def svc(conn):
    return PlanService(conn, RealForecastProvider())


def add_run(conn, config_id: str, k: int) -> str:
    i = next(_n)
    pid, rid = f"ap{i}", f"ar{i}"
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
        "INSERT INTO run_summary VALUES (?,1,?,?,?,?,?,?,?,2,3,4000,0,'{}','t')",
        (
            rid, 240000, 600 * (420 + 3 * k % 7), 600 * (300 + 17 * k % 40),
            120 + (11 * k) % 40, json.dumps({"1": 5 + k, "2": 3, "5": 2}),
            600 * (k % 4), 600 * (2 + k % 3),
        ),
    )
    seq = conn.execute("INSERT INTO ledger DEFAULT VALUES").lastrowid
    conn.execute("UPDATE run SET state='completed', completion_seq=? WHERE id=?", (seq, rid))
    return rid


def config_id(conn) -> str:
    return conn.execute("SELECT id FROM config_snapshot").fetchone()[0]


def forecast_rows(conn, plan_id: str) -> dict:
    out = {}
    for f in conn.execute("SELECT * FROM forecast WHERE plan_id=?", (plan_id,)).fetchall():
        out[f["method"]] = {
            "forecast": tuple(f),
            "values": [tuple(r) for r in conn.execute(
                "SELECT * FROM forecast_value WHERE forecast_id=? ORDER BY outcome", (f["id"],))],
            "cats": [tuple(r) for r in conn.execute(
                "SELECT * FROM forecast_category WHERE forecast_id=? ORDER BY category",
                (f["id"],))],
        }
    return out


def test_zero_runs_both_unavailable(conn, svc) -> None:
    ids = svc.create_plan(5, "entered", ENTERED)
    rows = forecast_rows(conn, ids["plan_id"])
    assert rows["neural"]["forecast"][4] == "unavailable"
    assert rows["baseline"]["forecast"][4] == "unavailable"
    assert rows["neural"]["values"] == []


def test_three_runs_baseline_only(conn, svc) -> None:
    svc.create_plan(5, "entered", ENTERED)
    for k in range(3):
        add_run(conn, config_id(conn), k)
    ids = svc.create_plan(5, "entered", ENTERED)
    f = conn.execute(
        "SELECT * FROM forecast WHERE plan_id=? AND method='neural'", (ids["plan_id"],)
    ).fetchone()
    assert f["status"] == "unavailable" and f["unavailable_reason"] == "insufficient_history"
    b = conn.execute(
        "SELECT * FROM forecast WHERE plan_id=? AND method='baseline'", (ids["plan_id"],)
    ).fetchone()
    assert b["status"] == "available"
    assert len(json.loads(b["training_run_ids_json"])) == 3


def test_six_runs_both_available_with_archive_fields(conn, svc) -> None:
    svc.create_plan(5, "entered", ENTERED)
    for k in range(6):
        add_run(conn, config_id(conn), k)
    ids = svc.create_plan(6, "entered", ENTERED)
    plan = conn.execute("SELECT * FROM plan WHERE id=?", (ids["plan_id"],)).fetchone()
    run_ids = json.loads(plan["history_run_ids_json"])
    assert len(run_ids) == 6 and plan["forecast_fingerprint"]
    for method in ("neural", "baseline"):
        f = conn.execute(
            "SELECT * FROM forecast WHERE plan_id=? AND method=?", (ids["plan_id"], method)
        ).fetchone()
        assert f["status"] == "available"
        assert json.loads(f["training_run_ids_json"]) == run_ids
        assert json.loads(f["library_versions_json"])["numpy"]
        assert json.loads(f["model_params_json"])
        assert f["created_at"]
        vals = conn.execute(
            "SELECT * FROM forecast_value WHERE forecast_id=?", (f["id"],)
        ).fetchall()
        assert {v["outcome"] for v in vals} == set(plans_mod.OUTCOMES)
        for v in vals:
            assert v["raw_value"] is not None and v["adjusted_value"] is not None
            assert isinstance(json.loads(v["adjustments_json"]), list)
        cats = conn.execute(
            "SELECT * FROM forecast_category WHERE forecast_id=?", (f["id"],)
        ).fetchall()
        assert len(cats) == 8
        n_adj = next(v["adjusted_value"] for v in vals if v["outcome"] == "defect_count")
        assert sum(c["expected_count"] for c in cats) == pytest.approx(n_adj)
        if method == "neural":
            scaling = json.loads(f["scaling_json"])
            assert set(scaling) == {"x", "y"}
            assert f["training_example_count"] == 5
        else:
            assert f["scaling_json"] is None


def test_old_forecast_rows_immutable_after_new_history(conn, svc) -> None:
    svc.create_plan(5, "entered", ENTERED)
    for k in range(6):
        add_run(conn, config_id(conn), k)
    first = svc.create_plan(6, "entered", ENTERED)["plan_id"]
    before = forecast_rows(conn, first)
    for k in range(6, 9):
        add_run(conn, config_id(conn), k)
    second = svc.create_plan(6, "entered", ENTERED)["plan_id"]
    assert forecast_rows(conn, first) == before
    assert forecast_rows(conn, second) != before


def test_neural_warnings_are_stored(conn, svc, monkeypatch) -> None:
    from ghostshift.forecast import neural, provider

    real = neural.neural_forecast

    def with_warning(history):
        result = real(history)
        return neural.NeuralForecast(
            status=result.status, reason=result.reason, raw_prediction=result.raw_prediction,
            warnings=["ConvergenceWarning: test warning"], model_params=result.model_params,
            scaling_json=result.scaling_json,
            training_example_count=result.training_example_count,
        )

    monkeypatch.setattr(provider, "neural_forecast", with_warning)
    svc.create_plan(5, "entered", ENTERED)
    for k in range(6):
        add_run(conn, config_id(conn), k)
    ids = svc.create_plan(6, "entered", ENTERED)
    f = conn.execute(
        "SELECT warnings_json FROM forecast WHERE plan_id=? AND method='neural'",
        (ids["plan_id"],),
    ).fetchone()
    assert json.loads(f["warnings_json"]) == ["ConvergenceWarning: test warning"]
