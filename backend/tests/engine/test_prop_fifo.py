"""Property test for FIFO assignment and worker concurrency.

Feature: ghostshift-production-intelligence, Property 7: FIFO assignment and worker concurrency

**Validates: Requirements 7.1, 7.2, 7.3, 7.4, 7.5, 7.6, 7.7, 6.11, 20.5, 23.7, 23.8**
"""

from __future__ import annotations

from hypothesis import given, settings, strategies as st

from ghostshift.engine.config import (
    NORMAL_SCENARIO,
    DefectSpec,
    InterruptionSpec,
    ScenarioSpec,
)
from ghostshift.engine.realization import draw_realization
from ghostshift.engine.simulate import EV_CORRECTION_START, simulate
from ghostshift.engine.staffing import correction_schedule
from ghostshift.engine.testkit import build_fixture


def reference_schedule(arrivals, durations, r):
    """Independent FIFO schedule. Returns {package_id: (worker, start, finish)}.

    arrivals/durations are dicts keyed by package ID. Packages are served in
    (arrival, package_id) order. A package goes to the lowest-ID idle worker
    (free <= arrival); when none is idle, to the earliest-free worker, lowest ID
    on ties.
    """
    free = {w: 0 for w in range(1, r + 1)}
    out = {}
    for pid in sorted(arrivals, key=lambda p: (arrivals[p], p)):
        a = arrivals[pid]
        chosen = None
        for w in range(1, r + 1):
            if free[w] <= a:
                chosen = w
                break
        if chosen is None:
            chosen = 1
            for w in range(2, r + 1):
                if free[w] < free[chosen]:
                    chosen = w
        start = a if a > free[chosen] else free[chosen]
        finish = start + durations[pid]
        free[chosen] = finish
        out[pid] = (chosen, start, finish)
    return out


def check_timeline(tl, r):
    arrivals = {p.package_id: p.release_tick for p in tl.packages if p.affected}
    durations = {p.package_id: p.duration_ticks for p in tl.packages if p.affected}
    ref = reference_schedule(arrivals, durations, r)

    free = {w: 0 for w in range(1, r + 1)}
    per_worker = {w: [] for w in range(1, r + 1)}
    engine = {}
    for p in tl.packages:
        if not p.affected:
            assert p.worker is None and p.start is None and p.finish is None
            continue
        pid = p.package_id
        assert tl.packages[pid - 1] is p
        engine[pid] = (p.worker, p.start, p.finish)
        # engine equals the independent reference
        assert (p.worker, p.start, p.finish) == ref[pid]
        assert p.finish == p.start + p.duration_ticks
        assert p.start >= p.release_tick
        per_worker[p.worker].append((p.start, p.finish, pid))

    # start = max(arrival, worker free), replaying in service order
    order = sorted(engine, key=lambda q: (arrivals[q], q))
    for pid in order:
        w, s, f = engine[pid]
        assert s == max(arrivals[pid], free[w])
        free[w] = f

    # no worker serves two packages at overlapping intervals
    for w, items in per_worker.items():
        items.sort()
        for (s1, f1, _), (s2, f2, _) in zip(items, items[1:]):
            assert f1 <= s2

    # service order is FIFO by (arrival, package id)
    started = [e.package_id for e in tl.events if e.type == EV_CORRECTION_START]
    assert started == order

    # correction_schedule agrees with simulate
    ids = sorted(engine)
    sched = correction_schedule([arrivals[i] for i in ids], [durations[i] for i in ids], r)
    assert len(sched) == len(ids)
    for a in sched:
        pid = ids[a.package_id - 1]
        assert (a.worker, a.start, a.finish) == engine[pid]
        assert a.arrival == arrivals[pid]

    # T_finish = max(T_line, last finish)
    last = max((v[2] for v in engine.values()), default=0)
    assert tl.t_line == tl.packages[-1].release_tick
    assert tl.t_finish == max(tl.t_line, last)
    if not engine:
        assert tl.t_finish == tl.t_line
    assert tl.workers == r


@st.composite
def small_configs(draw):
    n = draw(st.integers(1, 40))
    interval = draw(st.integers(1, 60))
    flags = draw(st.lists(st.booleans(), min_size=n, max_size=n))
    if draw(st.booleans()):
        flags = [False] * n  # zero-defect fixture
    defects = []
    for k, flag in enumerate(flags, start=1):
        if flag:
            dur = draw(st.integers(1, 400))
            cat = draw(st.integers(1, 8))
            defects.append(DefectSpec(k, cat, dur))
    interruptions = []
    cps = draw(st.lists(st.integers(1, n), unique=True, max_size=2))
    for i, cp in enumerate(sorted(cps), start=1):
        kind = draw(st.sampled_from(["conveyor_jam", "scanner_outage", "equipment_stoppage"]))
        interruptions.append(InterruptionSpec(i, cp, kind, draw(st.integers(1, 500))))
    spec = ScenarioSpec(package_count=n, line_interval_ticks=interval)
    spec, real = build_fixture(spec, defects, interruptions)
    r = draw(st.integers(1, max(len(defects), 1)))
    return spec, real, r


@settings(max_examples=100, deadline=None, database=None)
@given(small_configs())
def test_fifo_small_configurations(cfg):
    spec, real, r = cfg
    tl = simulate(spec, real, workers=r)
    check_timeline(tl, r)


@settings(max_examples=100, deadline=None, database=None)
@given(st.integers(0, 2**128 - 1), st.integers(1, 3))
def test_fifo_drawn_realizations(seed, r):
    real = draw_realization(seed)
    tl = simulate(NORMAL_SCENARIO, real, workers=r)
    check_timeline(tl, r)
