"""Unit tests for fixtures F13 and F14 (Requirement 26, PD-1, PD-2)."""

import json
from fractions import Fraction
from pathlib import Path

import pytest

from ghostshift.engine import units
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

GOLDEN = Path(__file__).resolve().parents[1] / "fixtures" / "units_golden.json"


def test_f13_basic_conversions():
    assert ticks_to_seconds(10) == 1
    assert ticks_to_minutes(600) == 1
    assert ticks_to_employee_hours(36000) == 1


def test_f13_shift_length():
    assert SHIFT_TICKS == 288000
    assert ticks_to_seconds(288000) == 28800
    assert ticks_to_minutes(288000) == 480
    assert ticks_to_employee_hours(288000) == 8


def test_f13_ideal_line_time():
    assert IDEAL_LINE_TICKS == 240000  # PD-2
    assert ticks_to_seconds(240000) == 24000
    assert ticks_to_minutes(240000) == 400


def test_f13_history_values():
    assert ticks_to_minutes(5700) == Fraction(19, 2)
    assert ticks_to_minutes_float(5700) == 9.5
    assert ticks_to_minutes(3000) == 5
    assert ticks_to_minutes(243000) == 405
    assert ticks_to_minutes_float(243000) == 405.0


def test_f13_inverse_conversions():
    assert seconds_to_ticks(1) == 10
    assert minutes_to_ticks(400) == 240000
    assert minutes_to_ticks(Fraction(19, 2)) == 5700
    with pytest.raises(ValueError):
        seconds_to_ticks(Fraction(1, 20))


def test_f14_two_line_operators_labor():
    # PD-1 (two Line_Operators) and PD-2 (400-minute line run)
    employee_ticks = 2 * minutes_to_ticks(400)
    assert employee_ticks == 2 * 240000
    hours = ticks_to_employee_hours(employee_ticks)
    assert hours == Fraction(40, 3)
    assert f"{hours.numerator / hours.denominator:.6f}" == "13.333333"
    assert round(hours * 10**6) == 13333333


def test_golden_constants_match_module():
    data = json.loads(GOLDEN.read_text(encoding="utf-8"))
    for name, value in data["constants"].items():
        assert getattr(units, name) == value, name


def test_golden_vectors():
    data = json.loads(GOLDEN.read_text(encoding="utf-8"))
    assert data["vectors"]
    for v in data["vectors"]:
        t = v["ticks"]
        assert ticks_to_seconds(t) == Fraction(v["seconds"]), v
        assert ticks_to_minutes(t) == Fraction(v["minutes"]), v
        assert ticks_to_employee_hours(t) == Fraction(v["employee_hours"]), v
