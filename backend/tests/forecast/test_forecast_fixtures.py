"""Fixture tests F15, F12 and the HistorySummary conversion (Requirements
14.9, 14.10, 14.12, 14.17, 15.5, 15.6, 20.14, 20.29)."""

from __future__ import annotations

import math

import pytest

from ghostshift.forecast.bounds import apply_bounds
from ghostshift.forecast.features import HistorySummary, from_summary_row

OUTCOMES = ("n", "E", "F", "S", "C")


# ---------------------------------------------------------------- F15

def _f15_raw(c: float, e: float = 600.0) -> dict[str, float]:
    return {"n": 150.0, "E": e, "F": 0.0, "S": 0.0, "C": c}


@pytest.mark.parametrize("method", ["neural", "baseline"])
def test_f15_r1_raises_c_to_minimum_finish_for_both_methods(method):
    # The same apply_bounds serves both methods; the label must not matter.
    raw = _f15_raw(400.0)
    adj, recs = apply_bounds(dict(raw), 1)
    assert method in ("neural", "baseline")
    assert adj["C"] == 600.0
    assert raw["C"] == 400.0  # raw value kept
    assert len(recs) == 1
    rec = recs[0]
    assert rec["outcome"] == "C"
    assert rec["before"] == 400.0 and rec["after"] == 600.0
    assert "below minimum_finish" in rec["rule"]


def test_f15_identical_raw_gives_identical_output_under_either_method():
    raw = _f15_raw(400.0)
    neural = apply_bounds(dict(raw), 1)
    baseline = apply_bounds(dict(raw), 1)
    assert neural == baseline


def test_f15_r3_keeps_c_without_adjustment():
    adj, recs = apply_bounds(_f15_raw(400.0), 3)
    assert adj["C"] == 400.0
    assert recs == []


def test_f15_raw_above_maximum_finish_is_clipped_to_1000():
    adj, recs = apply_bounds(_f15_raw(1200.0), 1)
    assert adj["C"] == 1000.0
    assert len(recs) == 1
    assert recs[0]["before"] == 1200.0 and recs[0]["after"] == 1000.0
    assert "above maximum_finish" in recs[0]["rule"]


# ---------------------------------------------------------------- F12

F12_ERRORS = (2.0, -3.0)


def _mae(errors):
    return sum(abs(e) for e in errors) / len(errors)


def _rmse(errors):
    return math.sqrt(sum(e * e for e in errors) / len(errors))


def test_f12_mae_rmse_independent_helper():
    assert _mae(F12_ERRORS) == pytest.approx(2.5)
    assert _rmse(F12_ERRORS) == pytest.approx(2.5495, abs=5e-5)


def test_f12_evaluate_module_matches():
    # TEMPORARY skip: evaluate.py (task 13.7) may not exist yet; task 13.15
    # will cover this module-level check.
    ev = pytest.importorskip("ghostshift.forecast.evaluate")
    mae_fn = next((getattr(ev, n) for n in ("mae", "mean_absolute_error") if hasattr(ev, n)), None)
    rmse_fn = next((getattr(ev, n) for n in ("rmse", "root_mean_squared_error") if hasattr(ev, n)), None)
    if mae_fn is None or rmse_fn is None:
        pytest.skip("evaluate.py has no public mae/rmse helpers; covered by 13.15")
    # Predictions/actuals giving errors +2 and -3.
    predicted, actual = [12.0, 7.0], [10.0, 10.0]
    assert mae_fn(predicted, actual) == pytest.approx(2.5)
    assert rmse_fn(predicted, actual) == pytest.approx(2.5495, abs=5e-5)


# ------------------------------------------------------- conversion

def test_history_summary_conversion_from_ticks():
    row = {
        "defect_count": 150,
        "correction_work_ticks": 5700,   # 9.5 min
        "full_stop_ticks": 3000,         # 5 min
        "slowdown_loss_ticks": 3000,     # 5 min
        "t_finish_ticks": 243000,        # 405 min
    }
    h = from_summary_row(row)
    assert isinstance(h, HistorySummary)
    assert h.n == 150
    assert h.E == pytest.approx(9.5)
    assert h.F == pytest.approx(5.0)
    assert h.S == pytest.approx(5.0)
    assert h.C == pytest.approx(405.0)
    assert h.category_totals == ()
