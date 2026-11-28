# Feature: ghostshift-production-intelligence, Property 19: Baseline equals the window mean
"""Property 19. **Validates: Requirements 14.1**"""

from __future__ import annotations

import math
from dataclasses import replace

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from ghostshift.forecast.baseline import AVAILABLE, UNAVAILABLE, baseline_forecast
from ghostshift.forecast.features import OUTCOME_NAMES, HistorySummary

_minutes = st.floats(min_value=0.0, max_value=1000.0, allow_nan=False, allow_infinity=False)

_summaries = st.builds(
    HistorySummary,
    n=st.integers(min_value=0, max_value=5000),
    E=_minutes,
    F=_minutes,
    S=_minutes,
    C=_minutes,
    category_totals=st.just(()),
)

_windows = st.lists(_summaries, min_size=1, max_size=20)


def _mean(window, name):
    return math.fsum(float(getattr(h, name)) for h in window) / len(window)


@settings(max_examples=100, deadline=None, database=None)
@given(window=_windows)
def test_each_outcome_equals_window_mean(window):
    result = baseline_forecast(window)
    assert result.status == AVAILABLE
    assert result.run_count == len(window)
    assert set(result.raw_values) == set(OUTCOME_NAMES)
    for name in OUTCOME_NAMES:
        assert result.raw_values[name] == pytest.approx(_mean(window, name), rel=1e-9, abs=1e-9)


@settings(max_examples=100, deadline=None, database=None)
@given(window=_windows, data=st.data())
def test_order_invariant(window, data):
    permuted = data.draw(st.permutations(window))
    a = baseline_forecast(window)
    b = baseline_forecast(permuted)
    for name in OUTCOME_NAMES:
        assert b.raw_values[name] == pytest.approx(a.raw_values[name], rel=1e-9, abs=1e-9)


@settings(max_examples=100, deadline=None, database=None)
@given(window=_windows)
def test_available_for_m_at_least_one(window):
    assert baseline_forecast(window).status == AVAILABLE


def test_unavailable_for_empty_window():
    result = baseline_forecast([])
    assert result.status == UNAVAILABLE
    assert result.run_count == 0
    assert result.raw_values == {}


@settings(max_examples=100, deadline=None, database=None)
@given(window=_windows, extra=_summaries, tag=st.integers(min_value=0, max_value=100))
def test_uses_no_data_outside_window(window, extra, tag):
    before = baseline_forecast(window)
    # Data outside the window (an extra run kept elsewhere) and non-outcome
    # fields inside the window must not change the result.
    _ = [extra]
    decorated = [replace(h, category_totals=(("cat", tag),)) for h in window]
    after = baseline_forecast(decorated)
    for name in OUTCOME_NAMES:
        assert after.raw_values[name] == pytest.approx(before.raw_values[name], rel=1e-9, abs=1e-9)
    # Result is exactly the window mean, so it cannot include `extra`.
    for name in OUTCOME_NAMES:
        assert before.raw_values[name] == pytest.approx(_mean(window, name), rel=1e-9, abs=1e-9)
