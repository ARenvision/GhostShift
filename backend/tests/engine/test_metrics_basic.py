"""Quick checks for engine/metrics.py (task 8.1). Fixtures F1, F11, F14, F10b are task 8.2."""

from __future__ import annotations

from fractions import Fraction

from ghostshift.engine import units
from ghostshift.engine.config import NORMAL_SCENARIO
from ghostshift.engine.metrics import EMPTY_UTILIZATION_LABEL, metrics, safe_ratio
from ghostshift.engine.simulate import simulate
from ghostshift.engine.testkit import build_fixture


def test_zero_defect_fixture_has_empty_schedule():
    spec, real = build_fixture(NORMAL_SCENARIO, [], [])
    m = metrics(simulate(spec, real), spec)
    assert m.correction_utilization == 0
    assert m.empty_schedule is True
    assert m.utilization_label == EMPTY_UTILIZATION_LABEL
    assert m.correction_effort_hours == 0
    assert m.line_availability == 1
    assert m.schedule_efficiency == 1
    assert m.queue_peak == 0
    assert m.accepted_at_shift_end == spec.package_count
    assert m.to_json()["empty_schedule"] is True


def test_line_labor_for_ideal_line_two_operators():
    spec, real = build_fixture(NORMAL_SCENARIO, [], [])
    tl = simulate(spec, real)
    assert tl.t_line == units.IDEAL_LINE_TICKS
    assert metrics(tl, spec).line_labor_hours == Fraction(40, 3)


def test_safe_ratio_zero_divisor_and_zero_load():
    assert safe_ratio(5, 0).empty_schedule is True
    assert safe_ratio(0, 7).value == 0
    assert safe_ratio(0, 7).empty_schedule is True
    ok = safe_ratio(1, 4)
    assert ok.value == Fraction(1, 4) and not ok.empty_schedule
