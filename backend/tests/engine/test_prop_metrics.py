"""Property test for labor and performance metric reconciliation [PD-1, PD-2].

Feature: ghostshift-production-intelligence, Property 8: Labor and performance metric reconciliation

**Validates: Requirements 8.1, 8.2, 8.3, 8.4, 8.5, 8.6, 8.7, 8.8, 8.9, 8.10, 8.11, 8.13, 20.7, 20.32**

Expected values are rebuilt from per-package intervals and per-worker busy
intervals. Production metric formulas are not reused. Timeline.packages is
zero-based (index i is package i + 1).
"""

from __future__ import annotations

from fractions import Fraction

from hypothesis import assume, given, settings, strategies as st

from ghostshift.engine import units
from ghostshift.engine.config import (
    NORMAL_SCENARIO,
    SLOWDOWN_KIND,
    DefectSpec,
    InterruptionSpec,
    ScenarioSpec,
)
from ghostshift.engine.metrics import LABOR_LABEL, metrics
from ghostshift.engine.realization import draw_realization
from ghostshift.engine.simulate import simulate
from ghostshift.engine.testkit import build_fixture

SHIFT = 288_000
HOUR = 36_000
STOP_KINDS = ["conveyor_jam", "scanner_outage", "equipment_stoppage"]


def _check(spec: ScenarioSpec, real, r: int) -> None:
    tl = simulate(spec, real, workers=r)
    m = metrics(tl, spec)
    n = spec.package_count
    assert len(tl.packages) == n

    # Per-package intervals (zero-based list).
    releases = [p.release_tick for p in tl.packages]
    t_line = releases[n - 1]
    finishes = [p.finish for p in tl.packages if p.finish is not None]
    t_finish = max([t_line, *finishes])

    # Per-worker busy intervals.
    busy: dict[int, list[tuple[int, int]]] = {w: [] for w in range(1, r + 1)}
    for p in tl.packages:
        if p.worker is not None:
            busy[p.worker].append((p.start, p.finish))
    for w, ivs in busy.items():
        ivs.sort()
        for (_, e1), (s2, _) in zip(ivs, ivs[1:]):
            assert e1 <= s2  # a worker never serves two packages at once
    load = sum(e - s for ivs in busy.values() for s, e in ivs)
    assigned = r * t_finish
    idle_ticks = sum(t_finish - sum(e - s for s, e in ivs) for ivs in busy.values())
    assert idle_ticks == assigned - load

    # Overtime from timestamps.
    line_ot = max(0, t_line - SHIFT)
    corr_ot = max(0, t_finish - SHIFT)
    employee_ot = spec.line_operators * line_ot + r * corr_ot

    # Accepted at 288,000 (inclusive) by scanning packages.
    accepted = 0
    for p in tl.packages:
        if p.release_tick > SHIFT:
            continue
        if p.category is None or p.finish <= SHIFT:
            accepted += 1

    # Queue peak by sweeping arrivals (release of affected) and starts.
    arrivals = [p.release_tick for p in tl.packages if p.category is not None]
    starts = [p.start for p in tl.packages if p.start is not None]
    peak = 0
    for t in set(arrivals) | set(starts):
        peak = max(peak, sum(a <= t for a in arrivals) - sum(s <= t for s in starts))

    # Interruptions.
    full_stop = sum(i.end - i.start for i in tl.interruptions if i.kind != SLOWDOWN_KIND)
    slow_elapsed = sum(i.end - i.start for i in tl.interruptions if i.kind == SLOWDOWN_KIND)
    slow_loss = sum(
        (i.end - i.start) - (i.end - i.start) * spec.slowdown_speed
        for i in tl.interruptions
        if i.kind == SLOWDOWN_KIND
    )

    # Timeline-level values.
    assert m.t_line == t_line and m.t_finish == t_finish
    assert m.correction_load_ticks == load == tl.correction_load

    # Hours (employee-ticks / 36,000).
    assert m.correction_effort_hours == Fraction(load, HOUR)
    assert m.line_labor_hours == Fraction(spec.line_operators * t_line, HOUR)
    assert m.correction_labor_hours == Fraction(assigned, HOUR)
    assert m.idle_hours == Fraction(idle_ticks, HOUR)
    assert m.elapsed_overtime_hours == Fraction(corr_ot, HOUR)
    assert m.employee_overtime_hours == Fraction(employee_ot, HOUR)

    # Throughput and ratios.
    assert m.accepted_at_shift_end == accepted
    assert m.throughput_per_hour == Fraction(accepted, 8)
    assert (m.line_availability_num, m.line_availability_den) == (t_line - full_stop, t_line)
    assert m.line_availability == Fraction(t_line - full_stop, t_line)
    assert (m.schedule_efficiency_num, m.schedule_efficiency_den) == (240_000, t_line)
    assert m.schedule_efficiency == Fraction(240_000, t_line)

    if load == 0:
        assert m.correction_utilization == 0
        assert m.empty_schedule is True
        assert m.utilization_label == "no corrections scheduled"
    else:
        assert m.correction_utilization == Fraction(load, assigned)
        assert 0 < m.correction_utilization <= 1
        assert m.empty_schedule is False
        assert m.utilization_label is None
        assert m.correction_utilization_num == load
        assert m.correction_utilization_den == assigned

    assert m.queue_peak == peak
    assert m.full_stop_ticks == full_stop
    assert m.slowdown_elapsed_ticks == slow_elapsed
    assert m.slowdown_loss_ticks == slow_loss

    # Cross-identities [PD-1: two Line_Operators].
    assert spec.line_operators == 2
    assert m.line_labor_hours + m.correction_labor_hours == Fraction(
        2 * t_line + r * t_finish, HOUR
    )
    assert m.correction_labor_hours == m.correction_effort_hours + m.idle_hours
    assert m.employee_overtime_hours >= m.elapsed_overtime_hours

    # Labels.
    assert LABOR_LABEL == "modeled assigned employee-hours"
    assert m.to_json()["labor_label"] == "modeled assigned employee-hours"
    assert units.ticks_to_employee_hours(HOUR) == 1


@settings(max_examples=100, deadline=None, database=None)
@given(seed=st.integers(0, 2**128 - 1), r=st.integers(1, 3))
def test_metric_reconciliation_drawn_realizations(seed: int, r: int) -> None:
    _check(NORMAL_SCENARIO, draw_realization(seed), r)


@st.composite
def small_configs(draw):
    n = draw(st.integers(1, 30))
    interval = draw(st.sampled_from([1, 5, 48, 500, 5_000, 12_000, 20_000]))
    spec = ScenarioSpec(package_count=n, line_interval_ticks=interval)
    ids = draw(st.lists(st.integers(1, n), unique=True, max_size=n))
    defects = [
        DefectSpec(
            i,
            draw(st.integers(1, 8)),
            draw(st.one_of(st.integers(1, 3_000), st.integers(100_000, 400_000))),
        )
        for i in ids
    ]
    cps = draw(st.lists(st.integers(1, n), unique=True, max_size=3))
    interruptions = []
    for k, cp in enumerate(sorted(cps), start=1):
        kind = draw(st.sampled_from([*STOP_KINDS, SLOWDOWN_KIND]))
        dur = draw(st.integers(1, 5_000)) * 2
        interruptions.append(InterruptionSpec(k, cp, kind, dur))
    r = draw(st.integers(1, 3))
    return spec, defects, interruptions, r


@settings(max_examples=100, deadline=None, database=None)
@given(small_configs())
def test_metric_reconciliation_small_configurations(cfg) -> None:
    spec, defects, interruptions, r = cfg
    spec, real = build_fixture(spec, defects, interruptions)
    try:
        simulate(spec, real, workers=r)
    except ValueError:
        assume(False)  # overlapping interruptions are not a valid configuration
    _check(spec, real, r)
