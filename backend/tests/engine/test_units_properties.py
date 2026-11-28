"""Property tests for unit conversion arithmetic (task 5.4).

Feature: ghostshift-production-intelligence, Property 28: Unit conversions and no inline conversion literals

These randomized tests cover conversion arithmetic only. The static
no-inline-literal lint (task 5.2) is not invoked here.

**Validates: Requirements 26.1, 26.2, 26.3, 26.4, 26.5, 26.6, 26.7, 20.28, 7.8**
"""

from fractions import Fraction

import pytest
from hypothesis import given, settings, strategies as st

from ghostshift.engine.units import (
    IDEAL_LINE_TICKS,
    SHIFT_TICKS,
    minutes_to_ticks,
    seconds_to_ticks,
    ticks_to_employee_hours,
    ticks_to_minutes,
    ticks_to_minutes_float,
    ticks_to_seconds,
)

PBT = settings(max_examples=200, deadline=None, database=None)

ticks = st.integers(min_value=0, max_value=10_000_000)
whole = st.integers(min_value=0, max_value=1_000_000)


@PBT
@given(t=ticks)
def test_exact_fraction_identities(t):
    assert ticks_to_seconds(t) == Fraction(t, 10)
    assert ticks_to_minutes(t) == Fraction(t, 600)
    assert ticks_to_employee_hours(t) == Fraction(t, 36_000)
    assert isinstance(ticks_to_seconds(t), Fraction)
    assert ticks_to_minutes_float(t) == float(Fraction(t, 600))


@PBT
@given(k=whole)
def test_whole_second_and_minute_round_trips(k):
    assert seconds_to_ticks(ticks_to_seconds(10 * k)) == 10 * k
    assert minutes_to_ticks(ticks_to_minutes(600 * k)) == 600 * k
    assert seconds_to_ticks(k) == 10 * k
    assert minutes_to_ticks(k) == 600 * k
    assert ticks_to_seconds(seconds_to_ticks(k)) == k
    assert ticks_to_minutes(minutes_to_ticks(k)) == k


@PBT
@given(n=st.integers(min_value=0, max_value=1000))
def test_half_tick_inputs_raise(n):
    with pytest.raises(ValueError):
        seconds_to_ticks(Fraction(2 * n + 1, 20))
    with pytest.raises(ValueError):
        minutes_to_ticks(Fraction(2 * n + 1, 1200))


@PBT
@given(st.just(None))
def test_shift_and_ideal_equivalences(_):
    assert SHIFT_TICKS == 288_000
    assert ticks_to_seconds(SHIFT_TICKS) == 28_800
    assert ticks_to_minutes(SHIFT_TICKS) == 480
    assert ticks_to_employee_hours(SHIFT_TICKS) == 8
    assert IDEAL_LINE_TICKS == 240_000
    assert ticks_to_minutes(IDEAL_LINE_TICKS) == 400
    assert minutes_to_ticks(400) == IDEAL_LINE_TICKS
    assert minutes_to_ticks(480) == SHIFT_TICKS


@PBT
@given(k=st.integers(min_value=0, max_value=50), t=ticks)
def test_labor_k_workers(k, t):
    assert ticks_to_employee_hours(k * t) == Fraction(k * t, 36_000)
    assert ticks_to_employee_hours(k * t) == k * ticks_to_employee_hours(t)
    # PD-1: two Line_Operators over the ideal line time.
    assert ticks_to_employee_hours(2 * IDEAL_LINE_TICKS) == Fraction(40, 3)
