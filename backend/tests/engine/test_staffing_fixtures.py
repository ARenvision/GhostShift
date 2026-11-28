"""Staffing fixtures F8, F9, F10 and F10b (task 9.2; Requirements 9, 20.8, 20.9, 20.32) [PD-1, PD-4].

Every expectation is computed by hand from the design. Package k releases at
tick line_interval_ticks * k; Timeline.packages is zero-based (package k is packages[k-1]).
"""

from __future__ import annotations

from fractions import Fraction

from ghostshift.engine import units
from ghostshift.engine.config import DefectSpec, ScenarioSpec
from ghostshift.engine.metrics import metrics
from ghostshift.engine.simulate import simulate, state_counts_at
from ghostshift.engine.staffing import (
    CONSTRAINT_LATE_ARRIVAL,
    CONSTRAINT_LINE_OVERRUN,
    CONSTRAINT_REASON,
    correction_schedule,
    staffing_analysis,
)
from ghostshift.engine.testkit import build_fixture


def _run(interval, defects, workers=1):
    spec, real = build_fixture(ScenarioSpec(line_interval_ticks=interval), defects, [])
    tl = simulate(spec, real, workers=workers)
    return spec, tl


def _pkg(tl, package_id):
    pkg = tl.packages[package_id - 1]
    assert pkg.package_id == package_id
    return pkg


def test_f8_late_defects_need_two_workers_while_capacity_reference_is_one():
    # Releases at 56 * k: package 4,998 at 279,888; 4,999 at 279,944; 5,000 at 280,000.
    # T_line = 5,000 * 56 = 280,000 <= 288,000, so no line overrun.
    # L = 3 * 3,000 = 9,000 and ceil(9,000 / 288,000) = 1 (capacity reference only).
    # r = 1: finishes 282,888, 285,888, 288,888 (> 288,000), infeasible.
    # r = 2: worker 1 279,888 -> 282,888; worker 2 279,944 -> 282,944;
    #        package 5,000 waits for worker 1: 282,888 -> 285,888 <= 288,000.
    defects = [DefectSpec(4998, 1, 3000), DefectSpec(4999, 1, 3000), DefectSpec(5000, 1, 3000)]
    spec, tl = _run(56, defects)
    assert [_pkg(tl, k).release_tick for k in (4998, 4999, 5000)] == [279_888, 279_944, 280_000]
    assert tl.t_line == 280_000

    res = staffing_analysis(tl, spec)
    assert res.constraint is None
    assert res.late_packages == ()
    assert res.correction_load_ticks == 9_000
    assert res.capacity_reference == 1
    assert res.r_min == 2
    assert res.r_min != res.capacity_reference
    assert res.additional_employees == 1  # PD-4
    assert res.total_workforce == spec.line_operators + 2  # PD-1
    assert res.t_finish == 285_888
    assert res.completes_within_shift is True

    arrivals = [279_888, 279_944, 280_000]
    durations = [3_000, 3_000, 3_000]
    assert max(a.finish for a in correction_schedule(arrivals, durations, 1)) == 288_888
    assert max(a.finish for a in correction_schedule(arrivals, durations, 2)) == 285_888


def test_f9_line_overrun_presents_no_staff_count():
    # T_line = 5,000 * 58 = 290,000 > 288,000.
    spec, tl = _run(58, [DefectSpec(100, 1, 1200)])
    assert tl.t_line == 290_000 > units.SHIFT_TICKS

    res = staffing_analysis(tl, spec)
    assert res.constraint == CONSTRAINT_LINE_OVERRUN == "line_overrun"
    assert res.r_min is None
    assert res.additional_employees is None
    assert res.total_workforce is None
    assert res.t_finish is None
    assert res.completes_within_shift is None
    assert res.reason == CONSTRAINT_REASON
    assert "added correction workers cannot resolve" in res.reason


def test_f10_late_arrival_for_every_staff_count():
    # Package 5,000 releases at 57 * 5,000 = 285,000; 285,000 + 3,300 = 288,300 > 288,000.
    spec, tl = _run(57, [DefectSpec(5000, 1, 3300)])
    assert _pkg(tl, 5000).release_tick == 285_000
    assert tl.t_line == 285_000

    res = staffing_analysis(tl, spec)
    assert res.constraint == CONSTRAINT_LATE_ARRIVAL == "late_arrival"
    assert [p.package_id for p in res.late_packages] == [5000]
    assert res.first_late_package.package_id == 5000
    assert res.first_late_package.finish_at_earliest == 288_300
    assert res.r_min is None
    assert res.additional_employees is None
    assert res.total_workforce is None
    assert res.t_finish is None
    assert res.completes_within_shift is None
    assert res.reason == CONSTRAINT_REASON

    # Every r from 1 to 5 still finishes after the shift end.
    for r in range(1, 6):
        _, tl_r = _run(57, [DefectSpec(5000, 1, 3300)], workers=r)
        assert tl_r.t_finish == 288_300 > units.SHIFT_TICKS
        sched = correction_schedule([285_000], [3_300], r)
        assert max(a.finish for a in sched) == 288_300 > units.SHIFT_TICKS


def test_f10b_finish_exactly_at_shift_end_is_on_time():
    # 285,000 + 3,000 = 288,000 = SHIFT_TICKS; equality is on time.
    spec, tl = _run(57, [DefectSpec(5000, 1, 3000)])
    assert _pkg(tl, 5000).release_tick == 285_000

    res = staffing_analysis(tl, spec)
    assert res.constraint is None
    assert res.late_packages == ()
    assert res.first_late_package is None
    assert res.r_min == 1
    assert res.additional_employees == 0
    assert res.t_finish == 288_000 == units.SHIFT_TICKS
    assert res.completes_within_shift is True

    assert state_counts_at(tl, units.SHIFT_TICKS)[1] == 5000  # inclusive shift end
    m = metrics(tl, spec)
    assert m.accepted_at_shift_end == 5000
    assert m.throughput_per_hour == Fraction(625)
