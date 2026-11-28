"""Quick checks for engine/staffing.py (task 9.1). Fixtures F8-F10b are task 9.2."""

from __future__ import annotations

from ghostshift.engine import units
from ghostshift.engine.config import NORMAL_SCENARIO, DefectSpec
from ghostshift.engine.realization import draw_realization
from ghostshift.engine.simulate import simulate
from ghostshift.engine.staffing import (
    CAPACITY_REFERENCE_LABEL,
    correction_schedule,
    staffing_analysis,
)
from ghostshift.engine.testkit import build_fixture

SPEC = NORMAL_SCENARIO


def test_zero_defects_r_min_1():
    spec, real = build_fixture(SPEC, [], [])
    res = staffing_analysis(simulate(spec, real), spec)
    assert res.constraint is None
    assert res.r_min == 1
    assert res.additional_employees == 0
    assert res.total_workforce == spec.line_operators + 1
    assert res.capacity_reference == 0
    assert res.empty_schedule
    assert res.correction_utilization == 0


def test_normal_draw_finishes_within_shift():
    spec = SPEC
    real = draw_realization(12345)
    res = staffing_analysis(simulate(spec, real), spec)
    assert res.constraint is None
    assert res.r_min is not None and res.r_min >= 1
    assert simulate(spec, real, workers=res.r_min).t_finish <= units.SHIFT_TICKS
    assert res.t_finish == simulate(spec, real, workers=res.r_min).t_finish
    if res.r_min > 1:
        assert simulate(spec, real, workers=res.r_min - 1).t_finish > units.SHIFT_TICKS


def test_capacity_reference_arithmetic_and_label():
    defects = [DefectSpec(100, 1, 3000), DefectSpec(200, 1, 3000)]
    spec, real = build_fixture(SPEC, defects, [])
    res = staffing_analysis(simulate(spec, real), spec)
    assert res.correction_load_ticks == 6000
    assert res.capacity_reference == 1  # ceil(6000 / 288000)
    assert res.capacity_reference_label == CAPACITY_REFERENCE_LABEL


def test_late_arrival_has_no_staff_count():
    spec = SPEC
    last = spec.package_count
    spec, real = build_fixture(SPEC, [DefectSpec(last, 1, units.SHIFT_TICKS)], [])
    res = staffing_analysis(simulate(spec, real), spec)
    assert res.constraint == "late_arrival"
    assert res.r_min is None and res.reason
    assert res.first_late_package.package_id == last


def test_correction_schedule_fifo_lowest_worker():
    out = correction_schedule([0, 0, 10], [100, 100, 5], 2)
    assert [(a.package_id, a.worker, a.start) for a in out] == [(1, 1, 0), (2, 2, 0), (3, 1, 100)]
