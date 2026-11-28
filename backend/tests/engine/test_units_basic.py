import json
from fractions import Fraction
from pathlib import Path

import pytest

from ghostshift.engine import units

GOLDEN = Path(__file__).resolve().parents[1] / "fixtures" / "units_golden.json"


def test_two_operators_ideal_line_employee_hours():
    hours = units.ticks_to_employee_hours(2 * units.IDEAL_LINE_TICKS)
    assert round(float(hours), 6) == 13.333333


def test_golden_vectors():
    data = json.loads(GOLDEN.read_text())
    for name, value in data["constants"].items():
        assert getattr(units, name) == value
    for v in data["vectors"]:
        t = v["ticks"]
        assert units.ticks_to_seconds(t) == Fraction(v["seconds"])
        assert units.ticks_to_minutes(t) == Fraction(v["minutes"])
        assert units.ticks_to_employee_hours(t) == Fraction(v["employee_hours"])


def test_inverse_and_integrality():
    assert units.seconds_to_ticks(30) == 300
    assert units.minutes_to_ticks(400) == units.IDEAL_LINE_TICKS
    assert isinstance(units.minutes_to_ticks(1), int)
    with pytest.raises(ValueError):
        units.seconds_to_ticks(Fraction(1, 20))
    assert units.ticks_to_minutes_float(300) == 0.5
