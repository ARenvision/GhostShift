"""Tests for forecast features and scaler (task 13.1, Requirement 13)."""

from __future__ import annotations

import dataclasses

import numpy as np

from ghostshift.forecast.features import (
    HistorySummary,
    forecast_input,
    from_summary_row,
    input_vector,
    outcome_vector,
    training_pairs,
)
from ghostshift.forecast.scaler import WindowScaler, fit_scalers


def _row(n: int, k: int) -> dict:
    return {
        "defect_count": n,
        "correction_work_ticks": 1200 * k,
        "full_stop_ticks": 600 * k,
        "slowdown_loss_ticks": 300 * k,
        "t_finish_ticks": 240_000 + 6000 * k,
        "category_totals_json": '{"a": 2, "b": 1}',
    }


def _history(m: int) -> list[HistorySummary]:
    return [from_summary_row(_row(i + 1, i + 1)) for i in range(m)]


def test_row_conversion_to_minutes() -> None:
    h = from_summary_row(_row(3, 1))
    assert (h.n, h.E, h.F, h.S, h.C) == (3, 2.0, 1.0, 0.5, 410.0)
    assert h.category_totals == (("a", 2), ("b", 1))
    assert outcome_vector(h).tolist() == [3, 2.0, 1.0, 0.5, 410.0]
    assert input_vector(h).tolist() == [3, 2.0, 1.5]


def test_m_runs_give_m_minus_one_aligned_pairs() -> None:
    hist = _history(6)
    X, Y = training_pairs(hist)
    assert X.shape == (5, 3) and Y.shape == (5, 5)
    for i in range(5):
        assert np.array_equal(X[i], input_vector(hist[i]))
        assert np.array_equal(Y[i], outcome_vector(hist[i + 1]))
    assert training_pairs(_history(1))[0].shape == (0, 3)


def test_forecast_input_is_last_run() -> None:
    hist = _history(4)
    assert np.array_equal(forecast_input(hist), input_vector(hist[-1]))


def test_scaling_uses_only_training_window() -> None:
    hist = _history(6)
    X, Y = training_pairs(hist)
    sx, sy = fit_scalers(X, Y)
    longer = hist + [from_summary_row(_row(99, 50))]
    # The longer history is passed elsewhere; the fitted scalers do not change.
    training_pairs(longer)
    assert np.allclose(sx.mean, X.mean(axis=0))
    assert np.allclose(sy.scale, Y.std(axis=0))
    X2, Y2 = training_pairs(hist)
    sx2, sy2 = fit_scalers(X2, Y2)
    assert np.array_equal(sx.mean, sx2.mean) and np.array_equal(sy.scale, sy2.scale)
    assert sx.to_json()["mean"] == [float(v) for v in sx.mean]


def test_seed_is_not_a_field() -> None:
    names = {f.name for f in dataclasses.fields(HistorySummary)}
    assert names == {"n", "E", "F", "S", "C", "category_totals"}
    assert not any("seed" in name.lower() for name in names)


def test_zero_variance_columns_do_not_divide_by_zero() -> None:
    data = np.array([[1.0, 5.0], [2.0, 5.0], [3.0, 5.0]])
    sc = WindowScaler().fit(data)
    out = sc.transform(data)
    assert np.all(np.isfinite(out))
    assert sc.scale[1] == 1.0
    assert np.allclose(out[:, 1], 0.0)
    assert np.allclose(sc.inverse_transform(out), data)
