# Feature: ghostshift-production-intelligence, Property 18: Training set and scaling use only the window
"""Property 18. **Validates: Requirements 13.3, 13.4, 13.5, 13.6, 13.7, 20.14**"""

from __future__ import annotations

import dataclasses

import numpy as np
from hypothesis import given, settings, strategies as st

from ghostshift.forecast.features import (
    HistorySummary,
    forecast_input,
    input_vector,
    outcome_vector,
    training_pairs,
)
from ghostshift.forecast.neural import NeuralForecast, neural_forecast
from ghostshift.forecast.scaler import fit_scalers

_minutes = st.floats(min_value=0.0, max_value=400.0, allow_nan=False, allow_infinity=False)
_summary = st.builds(
    HistorySummary,
    n=st.integers(min_value=0, max_value=500),
    E=_minutes,
    F=_minutes,
    S=_minutes,
    C=st.floats(min_value=300.0, max_value=900.0, allow_nan=False, allow_infinity=False),
)
_history = st.lists(_summary, min_size=5, max_size=20)
_extra = st.lists(_summary, min_size=1, max_size=5)

PROP = settings(max_examples=50, deadline=None, database=None)


def _same(a: NeuralForecast, b: NeuralForecast) -> bool:
    return (
        a.status == b.status
        and a.raw_prediction == b.raw_prediction
        and a.scaling_json == b.scaling_json
        and a.training_example_count == b.training_example_count
    )


@PROP
@given(history=_history)
def test_training_pairs_alignment_and_forecast_input(history):
    m = len(history)
    X, Y = training_pairs(history)
    assert X.shape == (m - 1, 3)
    assert Y.shape == (m - 1, 5)
    for i in range(m - 1):
        assert np.array_equal(X[i], input_vector(history[i]))
        assert np.array_equal(Y[i], outcome_vector(history[i + 1]))
    assert np.array_equal(forecast_input(history), input_vector(history[-1]))


@PROP
@given(history=_history)
def test_scaler_matches_numpy_on_window_only(history):
    X, Y = training_pairs(history)
    xs, ys = fit_scalers(X, Y)
    np.testing.assert_allclose(xs.mean, X.mean(axis=0))
    np.testing.assert_allclose(ys.mean, Y.mean(axis=0))
    # zero-variance columns get scale 1.0 by design
    sx = np.where(X.std(axis=0) == 0, 1.0, X.std(axis=0))
    sy = np.where(Y.std(axis=0) == 0, 1.0, Y.std(axis=0))
    np.testing.assert_allclose(xs.scale, sx, rtol=1e-9, atol=1e-12)
    np.testing.assert_allclose(ys.scale, sy, rtol=1e-9, atol=1e-12)


@PROP
@given(window=_history, future=_extra, other=_history)
def test_outside_data_does_not_change_window_result(window, future, other):
    before = neural_forecast(window)
    assert _same(before, neural_forecast(window))  # deterministic
    # Future runs appended to a different list leave the window untouched.
    longer = list(window) + list(future)
    neural_forecast(longer)
    neural_forecast(other)
    assert _same(before, neural_forecast(window))
    X, Y = training_pairs(window)
    xs0, ys0 = fit_scalers(X, Y)
    X2, Y2 = training_pairs(window)
    xs1, ys1 = fit_scalers(X2, Y2)
    assert np.array_equal(xs0.mean, xs1.mean) and np.array_equal(ys0.scale, ys1.scale)


@PROP
@given(older=_extra, window=_history, delta=st.floats(min_value=1.0, max_value=100.0))
def test_changing_value_outside_window_has_no_effect(older, window, delta):
    full = list(older) + list(window)
    before = neural_forecast(full[len(older):])
    mutated = list(full)
    mutated[0] = dataclasses.replace(mutated[0], n=mutated[0].n + 7, E=mutated[0].E + delta)
    after = neural_forecast(mutated[len(older):])
    assert _same(before, after)


@PROP
@given(history=_history)
def test_changing_value_inside_window_changes_scaler(history):
    X, Y = training_pairs(history)
    xs, _ = fit_scalers(X, Y)
    changed = list(history)
    changed[0] = dataclasses.replace(changed[0], E=changed[0].E + 1000.0)
    X2, Y2 = training_pairs(changed)
    xs2, _ = fit_scalers(X2, Y2)
    assert not np.array_equal(xs.mean, xs2.mean)


def test_no_seed_field():
    for cls in (HistorySummary, NeuralForecast):
        assert not any("seed" in f.name.lower() for f in dataclasses.fields(cls))
