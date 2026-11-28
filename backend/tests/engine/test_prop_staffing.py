"""Property test for staffing minimality, feasibility, and monotonicity [PD-1, PD-4].

Feature: ghostshift-production-intelligence, Property 10: Staffing minimality, feasibility, and monotonicity

**Validates: Requirements 9.2, 9.3, 9.4, 9.5, 9.6, 9.7, 9.8, 9.9, 9.15, 20.8, 20.9**

Efficiency: line timing does not depend on the correction-worker count, so the
arrivals and T_line come from one simulation. T_finish(r) for every r in
1..max(n, 1) comes from an independent test-only FIFO oracle (a min-heap of
worker free times). Any idle worker starts a package at its arrival, so the
heap gives the same start and finish times as "lowest-ID idle worker" without
reusing the engine's worker-choice code. The oracle is cross-checked against full
simulations at r = 1, r_min - 1, r_min, and max(n, 1). Each simulation is computed
once per example and reused. Timeline.packages is zero-based.
"""

from __future__ import annotations

import heapq

from hypothesis import given, settings, strategies as st

from ghostshift.engine.config import (
    DefectSpec,
    InterruptionSpec,
    ScenarioSpec,
)
from ghostshift.engine.realization import draw_realization
from ghostshift.engine.simulate import simulate
from ghostshift.engine.staffing import (
    CONSTRAINT_LATE_ARRIVAL,
    CONSTRAINT_LINE_OVERRUN,
    staffing_analysis,
)
from ghostshift.engine.testkit import build_fixture

SHIFT = 288_000


def _ceil_div(a: int, b: int) -> int:
    return -(-a // b)


def oracle_t_finish(t_line: int, jobs: list[tuple[int, int, int]], r: int) -> int:
    """Independent FIFO T_finish. jobs = (arrival, package_id, duration)."""
    free = [0] * r
    last = 0
    for arrival, _pid, duration in sorted(jobs):
        start = max(arrival, heapq.heappop(free))
        finish = start + duration
        heapq.heappush(free, finish)
        last = max(last, finish)
    return max(t_line, last)


def _check(spec: ScenarioSpec, real) -> None:
    sims: dict[int, object] = {}

    def sim(r: int):
        if r not in sims:
            sims[r] = simulate(spec, real, workers=r)
        return sims[r]

    tl = sim(1)
    res = staffing_analysis(tl, spec)
    n = len(real.defects)

    # Independent expectations from per-package data.
    t_line = tl.packages[spec.package_count - 1].release_tick
    assert res.t_line == t_line == tl.t_line
    jobs = [
        (tl.packages[d.package_id - 1].release_tick, d.package_id, d.duration_ticks)
        for d in real.defects
    ]
    late = [(pid, a, dur) for a, pid, dur in jobs if a + dur > SHIFT]
    load = sum(dur for _, _, dur in jobs)

    # Capacity reference (never the staffing result).
    assert res.correction_load_ticks == load
    assert res.capacity_reference == _ceil_div(load, SHIFT)
    assert res.n_defects == n

    # T_finish(r) for all r from the oracle; non-increasing over 1..max(n, 1).
    top = max(n, 1)
    finish = {r: oracle_t_finish(t_line, jobs, r) for r in range(1, top + 1)}
    for r in range(1, top):
        assert finish[r + 1] <= finish[r]

    # Constraint classification.
    if t_line > SHIFT:
        assert res.constraint == CONSTRAINT_LINE_OVERRUN
    elif late:
        assert res.constraint == CONSTRAINT_LATE_ARRIVAL
        assert sorted(p.package_id for p in res.late_packages) == sorted(
            pid for pid, _, _ in late
        )
    else:
        assert res.constraint is None
    assert (res.constraint == CONSTRAINT_LINE_OVERRUN) == (t_line > SHIFT)

    if res.constraint is not None:
        assert res.r_min is None
        assert res.additional_employees is None
        assert res.t_finish is None
        # No staff count is sufficient: every r finishes after the shift.
        assert all(f > SHIFT for f in finish.values())
        checked = {1, top}
    else:
        # Feasibility and minimality.
        r_min = res.r_min
        assert r_min is not None and 1 <= r_min <= top
        assert finish[r_min] <= SHIFT
        assert r_min == 1 or finish[r_min - 1] > SHIFT
        assert res.additional_employees == r_min - 1

        # Reuse of original arrivals and durations.
        assert sim(r_min).t_finish == res.t_finish == finish[r_min]

        # Capacity reference is a lower bound when feasible.
        assert res.capacity_reference <= r_min
        checked = {1, r_min, top} | ({r_min - 1} if r_min > 1 else set())

    # Cross-check the oracle against full simulations at meaningful counts.
    for r in sorted(checked):
        full = sim(r)
        assert full.t_finish == finish[r], (r, full.t_finish, finish[r])
        assert full.t_line == t_line


@settings(max_examples=100, deadline=None, database=None)
@given(seed=st.integers(0, 2**128 - 1))
def test_staffing_drawn_realizations(seed: int) -> None:
    _check(ScenarioSpec(), draw_realization(seed))


@st.composite
def _fixtures(draw):
    interval = draw(st.one_of(st.integers(40, 51), st.integers(52, 60)))
    spec = ScenarioSpec(line_interval_ticks=interval)
    n = draw(st.integers(0, 12))
    near_end = st.integers(4900, 5000)
    anywhere = st.integers(1, 5000)
    ids = draw(
        st.lists(
            st.one_of(near_end, anywhere), min_size=n, max_size=n, unique=True
        )
    )
    # Mostly production-range durations; sometimes long enough to arrive late.
    durations = st.one_of(
        st.integers(1200, 3000),
        st.integers(1, 60_000),
        st.integers(20_000, 60_000),
    )
    defects = [
        DefectSpec(pid, draw(st.integers(1, 8)), draw(durations)) for pid in ids
    ]
    interruptions: list[InterruptionSpec] = []
    if draw(st.booleans()):
        interruptions.append(
            InterruptionSpec(
                1,
                draw(st.sampled_from([1000, 2000, 3000, 4000])),
                "equipment_stoppage",
                draw(st.integers(4800, 9000)),
            )
        )
    return build_fixture(spec, defects, interruptions)


@settings(max_examples=100, deadline=None, database=None)
@given(fixture=_fixtures())
def test_staffing_test_configurations(fixture) -> None:
    spec, real = fixture
    _check(spec, real)
