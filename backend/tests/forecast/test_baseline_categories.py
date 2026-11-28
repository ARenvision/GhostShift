"""Baseline and category forecast tests (Requirements 14.1, 14.14, 14.15, 14.16)."""

from __future__ import annotations

import pytest
from hypothesis import given, strategies as st

from ghostshift.forecast.baseline import baseline_forecast
from ghostshift.forecast.categories import CATEGORY_KEYS, category_forecast, category_shares
from ghostshift.forecast.features import HistorySummary


def _h(n, E, F, S, C, cats=()):
    return HistorySummary(n=n, E=E, F=F, S=S, C=C, category_totals=tuple(cats))


def test_mean_equals_hand_arithmetic():
    hist = [_h(10, 20.0, 1.0, 2.0, 300.0), _h(20, 40.0, 3.0, 4.0, 400.0)]
    b = baseline_forecast(hist)
    assert b.status == "available"
    assert b.run_count == 2
    assert b.raw_values == {"n": 15.0, "E": 30.0, "F": 2.0, "S": 3.0, "C": 350.0}


def test_available_from_one_run_unavailable_with_zero():
    one = baseline_forecast([_h(5, 6.0, 0.0, 0.0, 250.0)])
    assert one.status == "available" and one.raw_values["C"] == 250.0
    zero = baseline_forecast([])
    assert zero.status == "unavailable" and zero.reason and zero.run_count == 0


@given(
    st.lists(
        st.lists(st.integers(0, 50), min_size=8, max_size=8), min_size=1, max_size=6
    ),
    st.floats(0, 1000, allow_nan=False),
)
def test_shares_sum_to_one_and_counts_sum_to_n(rows, adjusted_n):
    hist = [
        _h(1, 1.0, 0.0, 0.0, 1.0, [(str(i + 1), v) for i, v in enumerate(r)])
        for r in rows
    ]
    shares = category_shares(hist)
    assert set(shares) == set(CATEGORY_KEYS)
    assert sum(shares.values()) == pytest.approx(1.0)
    fc = category_forecast(adjusted_n, shares)
    assert sum(fc.values()) == pytest.approx(adjusted_n)
    assert all(v >= 0 for v in fc.values())


def test_expected_counts_stay_fractional():
    hist = [_h(3, 1.0, 0.0, 0.0, 1.0, [("1", 1), ("2", 2)])]
    shares = category_shares(hist)
    assert shares["1"] == pytest.approx(1 / 3) and shares["3"] == 0.0
    fc = category_forecast(10.0, shares)
    assert fc["1"] == pytest.approx(10 / 3)
    assert fc["1"] != round(fc["1"])
    assert sum(fc.values()) == pytest.approx(10.0)


def test_zero_total_is_safe_and_equal():
    for hist in ([], [_h(0, 0.0, 0.0, 0.0, 1.0)]):
        shares = category_shares(hist)
        assert set(shares) == set(CATEGORY_KEYS)
        assert all(s == pytest.approx(1 / 8) for s in shares.values())
        assert sum(category_forecast(16.0, shares).values()) == pytest.approx(16.0)
