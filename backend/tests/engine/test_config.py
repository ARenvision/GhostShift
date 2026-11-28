from fractions import Fraction

import pytest

from ghostshift.engine import config, units
from ghostshift.engine.config import (
    ERROR_CATEGORIES,
    INTERRUPTION_TICK_RANGES,
    NORMAL_SCENARIO,
    DefectSpec,
    InterruptionSpec,
    Realization,
    ScenarioSpec,
)


def test_normal_scenario_constants():
    s = NORMAL_SCENARIO
    assert s.package_count == 5000
    assert s.line_interval_ticks == 48
    assert s.line_operators == 2
    assert s.correction_workers == 1
    assert s.shift_ticks == units.SHIFT_TICKS
    assert s.slowdown_speed == Fraction(1, 2)
    assert s.package_count * s.line_interval_ticks == units.IDEAL_LINE_TICKS


def test_category_names_in_order():
    assert list(ERROR_CATEGORIES) == list(range(1, 9))
    assert ERROR_CATEGORIES[1] == "Incorrect shipping label"
    assert ERROR_CATEGORIES[5] == "Barcode scanning failure"
    assert ERROR_CATEGORIES[8] == "Sorting or routing error"


def test_interruption_ranges_in_ticks():
    assert INTERRUPTION_TICK_RANGES == {
        "conveyor_jam": (3000, 7200),
        "scanner_outage": (1800, 4800),
        "equipment_stoppage": (4800, 9000),
        "production_slowdown": (6000, 12000),
    }
    assert config.DEFECT_TICK_RANGE == (1200, 3000)


def test_slowdown_validation():
    assert config.slowdown_work_ticks(6000, Fraction(1, 2)) == 3000
    with pytest.raises(ValueError):
        config.slowdown_work_ticks(6001, Fraction(1, 2))
    with pytest.raises(ValueError):
        InterruptionSpec(1, 1000, "production_slowdown", 6001)
    InterruptionSpec(1, 1000, "production_slowdown", 6000)
    with pytest.raises(ValueError):
        ScenarioSpec(slowdown_speed=Fraction(1, 3))


def test_realization_and_defect_validation():
    r = Realization((DefectSpec(5, 3, 1200),), ())
    assert r.defects[0].category == 3
    with pytest.raises(ValueError):
        DefectSpec(5, 9, 1200)
