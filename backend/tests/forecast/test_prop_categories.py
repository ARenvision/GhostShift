# Feature: ghostshift-production-intelligence, Property 21: Category forecast preserves total and shares
"""**Validates: Requirements 14.12, 14.14**"""

from __future__ import annotations

import math

from hypothesis import given, settings, strategies as st

from ghostshift.forecast.categories import CATEGORY_KEYS, category_forecast, category_shares
from ghostshift.forecast.features import HistorySummary

_totals = st.lists(st.integers(min_value=0, max_value=500), min_size=8, max_size=8)
_windows = st.lists(_totals, min_size=1, max_size=10)
_adjusted = st.floats(min_value=100.0, max_value=200.0, allow_nan=False)


def _history(window):
    return [
        HistorySummary(
            n=sum(t), E=0.0, F=0.0, S=0.0, C=0.0,
            category_totals=tuple((str(i + 1), v) for i, v in enumerate(t)),
        )
        for t in window
    ]


@settings(max_examples=200, deadline=None, database=None)
@given(window=_windows, adjusted_n=_adjusted)
def test_category_forecast_preserves_total_and_shares(window, adjusted_n):
    shares = category_shares(_history(window))
    assert set(shares) == set(CATEGORY_KEYS) == {str(c) for c in range(1, 9)}
    assert all(s >= 0 for s in shares.values())

    sums = [sum(t[i] for t in window) for i in range(8)]
    total = sum(sums)

    if total > 0:
        assert math.isclose(sum(shares.values()), 1.0, abs_tol=1e-9)
        for i in range(8):
            assert math.isclose(shares[str(i + 1)], sums[i] / total, rel_tol=1e-12, abs_tol=1e-15)
            # proportional: share_i * total == observed window sum
            assert math.isclose(shares[str(i + 1)] * total, sums[i], abs_tol=1e-6)
    else:
        # documented zero-total behaviour: equal shares of 1/8
        assert all(math.isclose(s, 1.0 / 8, abs_tol=1e-15) for s in shares.values())
        assert math.isclose(sum(shares.values()), 1.0, abs_tol=1e-9)

    forecast = category_forecast(adjusted_n, shares)
    assert set(forecast) == set(CATEGORY_KEYS)
    assert all(v >= 0 for v in forecast.values())
    assert math.isclose(sum(forecast.values()), adjusted_n, rel_tol=1e-9)
    for k in CATEGORY_KEYS:
        assert forecast[k] == adjusted_n * shares[k]  # no rounding
    if total > 0:
        # fractional: not rounded to integers unless the share product is exact
        assert all(
            math.isclose(forecast[k], adjusted_n * sums[i] / total, rel_tol=1e-12, abs_tol=1e-12)
            for i, k in enumerate(CATEGORY_KEYS)
        )
