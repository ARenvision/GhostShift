"""Forecaster unit tests (task 13.9; Requirements 13.2, 13.3, 13.9, 15.6, 15.8, 20.14).

Already covered elsewhere, not repeated here:
- Requirement 13.2 MLPRegressor parameters: test_neural.py::test_model_params_match_configuration.
- Non-convergence warning captured at the model (max_iter=1):
  test_neural.py::test_convergence_warning_captured.
- Walk-forward hand example and no archive write (13.3, 15.8):
  test_walkforward.py::test_baseline_only_short_history_hand_example and
  ::test_from_db_writes_no_forecast_rows.
- Bounded versus raw error arithmetic: test_evaluate.py::test_bounded_and_raw_bases_differ.

Added here: the warning stored in the archived forecast row through the real
provider, scaler statistics from a hand fixture, and the evaluate() table labels.
"""

from __future__ import annotations

import json

import numpy as np
import pytest

from ghostshift.forecast import neural
from ghostshift.forecast.evaluate import evaluate
from ghostshift.forecast.provider import RealForecastProvider
from ghostshift.forecast.scaler import WindowScaler, fit_scalers
from ghostshift.persistence.db import connect
from ghostshift.services import plans as plans_mod
from ghostshift.services.plans import PlanService

ENTERED = {o: 1.0 for o in plans_mod.OUTCOMES}


@pytest.fixture()
def conn(tmp_path):
    c = connect(tmp_path / "units.sqlite3")
    yield c
    c.close()


def _add_run(conn, config_id: str, k: int) -> None:
    pid, rid = f"up{k}", f"ur{k}"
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


def test_nonconvergence_warning_stored_in_archived_row(conn, monkeypatch) -> None:
    monkeypatch.setattr(neural, "MAX_ITER", 1)  # test only
    svc = PlanService(conn, RealForecastProvider())
    svc.create_plan(5, "entered", ENTERED)
    cfg = conn.execute("SELECT id FROM config_snapshot").fetchone()[0]
    for k in range(6):
        _add_run(conn, cfg, k)
    ids = svc.create_plan(6, "entered", ENTERED)
    row = conn.execute(
        "SELECT status, warnings_json, model_params_json FROM forecast "
        "WHERE plan_id=? AND method='neural'",
        (ids["plan_id"],),
    ).fetchone()
    assert row["status"] == "available"
    assert any("ConvergenceWarning" in w for w in json.loads(row["warnings_json"]))
    assert json.loads(row["model_params_json"])["max_iter"] == 1


def test_scaler_mean_and_scale_from_hand_fixture() -> None:
    # Column 0: 1, 3 -> mean 2, population std 1. Column 1: 10, 20, ... see Y below.
    X = np.array([[1.0, 10.0], [3.0, 20.0]])
    Y = np.array([[2.0, 0.0], [6.0, 0.0], [10.0, 0.0]])
    sx, sy = fit_scalers(X, Y)
    assert sx.mean.tolist() == [2.0, 15.0]
    assert sx.scale.tolist() == [1.0, 5.0]
    # Y column 0: mean 6, population variance (16+0+16)/3, std sqrt(32/3); column 1 constant -> 1.0.
    assert sy.mean.tolist() == [6.0, 0.0]
    assert sy.scale[0] == pytest.approx((32.0 / 3.0) ** 0.5)
    assert sy.scale[1] == 1.0
    assert sx.transform([[3.0, 10.0]]).tolist() == [[1.0, -1.0]]
    assert sx.to_json() == {"mean": [2.0, 15.0], "scale": [1.0, 5.0]}


def test_unfitted_scaler_rejected() -> None:
    with pytest.raises(ValueError):
        WindowScaler().mean


def test_evaluate_tables_carry_own_label_and_primary_flag(conn) -> None:
    bounded, raw = evaluate(conn, "bounded"), evaluate(conn, "raw")
    assert bounded["basis"] == "bounded" and bounded["primary"] is True
    assert raw["basis"] == "raw" and raw["primary"] is False
    assert bounded["label"] != raw["label"]
    assert "primary" in bounded["label"] and "not the primary" not in bounded["label"]
    assert "not the primary" in raw["label"]
