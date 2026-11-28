"""Metric fixtures F1, F11, F14 and F10b (task 8.2; Requirements 8, 29) [PD-1, PD-2].

All expectations are exact Fractions computed by hand from the design.
"""

from __future__ import annotations

from fractions import Fraction

import pytest

from ghostshift.engine import units
from ghostshift.engine.config import NORMAL_SCENARIO, DefectSpec, ScenarioSpec
from ghostshift.engine.metrics import EMPTY_UTILIZATION_LABEL, metrics
from ghostshift.engine.simulate import simulate, state_counts_at
from ghostshift.engine.testkit import build_fixture

F2_DEFECTS = [
    DefectSpec(10, 1, 1200),
    DefectSpec(11, 1, 3000),
    DefectSpec(12, 1, 1500),
]


def _run(defects, workers=1, spec=NORMAL_SCENARIO):
    spec, real = build_fixture(spec, defects, [])
    tl = simulate(spec, real, workers=workers)
    return tl, metrics(tl, spec)


@pytest.mark.parametrize("r", [1, 3])
def test_f1_zero_defects(r):
    tl, m = _run([], workers=r)
    assert tl.t_line == tl.t_finish == 240_000
    assert m.t_line == m.t_finish == 240_000
    assert m.correction_load_ticks == 0
    assert m.correction_effort_hours == 0
    assert m.line_availability == 1
    assert m.schedule_efficiency == 1
    assert m.correction_utilization == 0
    assert m.empty_schedule is True
    assert m.utilization_label == EMPTY_UTILIZATION_LABEL == "no corrections scheduled"


def test_f11_labor_and_utilization_exact():
    _, m = _run(F2_DEFECTS, workers=1)
    assert m.t_line == 240_000 and m.t_finish == 240_000
    assert m.correction_load_ticks == 5_700
    # Line labor: 2 * 240,000 / 36,000 = 40/3 = 13.333333
    assert m.line_labor_hours == Fraction(40, 3)
    # Correction labor: 1 * 240,000 / 36,000 = 20/3 = 6.666667
    assert m.correction_labor_hours == Fraction(20, 3)
    # Effort: 5,700 / 36,000 = 57/360 = 19/120 = 0.158333
    assert m.correction_effort_hours == Fraction(57, 360)
    # Idle: (240,000 - 5,700) / 36,000 = 234,300 / 36,000 = 781/120 = 6.508333
    assert m.idle_hours == Fraction(781, 120)
    # Utilization: 5,700 / 240,000 = 19/800 = 0.02375
    assert m.correction_utilization == Fraction(19, 800) == Fraction(2375, 100_000)
    assert m.empty_schedule is False
    assert m.utilization_label is None


def test_f14_400_minutes_two_operators():
    ticks = units.minutes_to_ticks(400)
    assert ticks == 240_000
    hours = units.ticks_to_employee_hours(NORMAL_SCENARIO.line_operators * ticks)
    assert hours == Fraction(40, 3)
    assert f"{float(hours):.6f}" == "13.333333"
    _, m = _run([])
    assert m.line_labor_hours == hours


def _pkg(tl, package_id):
    """Timeline.packages is zero-based: index i is package i + 1."""
    pkg = tl.packages[package_id - 1]
    assert pkg.package_id == package_id
    return pkg


def test_f10b_shift_end_acceptance_is_inclusive():
    spec = ScenarioSpec(line_interval_ticks=57)
    tl, m = _run([DefectSpec(5000, 1, 3000)], workers=1, spec=spec)
    assert _pkg(tl, 5000).release_tick == 285_000
    assert tl.t_finish == 288_000
    assert state_counts_at(tl, units.SHIFT_TICKS)[1] == 5000
    assert m.accepted_at_shift_end == 5000
    assert m.throughput_per_hour == Fraction(625)


def test_f10b_contrast_completion_after_shift_end_is_late():
    spec = ScenarioSpec(line_interval_ticks=57)
    tl, m = _run([DefectSpec(5000, 1, 3300)], workers=1, spec=spec)
    assert _pkg(tl, 5000).release_tick == 285_000
    assert tl.t_finish == 288_300
    assert state_counts_at(tl, units.SHIFT_TICKS)[1] == 4999
    assert m.accepted_at_shift_end == 4999
    assert m.elapsed_overtime_hours > 0
