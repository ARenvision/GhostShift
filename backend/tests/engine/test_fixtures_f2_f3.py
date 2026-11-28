"""Fixture tests F2 and F3 (task 7.3): FIFO, concurrency, same-instant free-then-queue.

Defaults used (PD-1, PD-2): line interval 48 ticks, so package k is released and
inspected at tick 48 * k. All values are integer ticks.
"""

from __future__ import annotations

from ghostshift.engine import units
from ghostshift.engine.config import NORMAL_SCENARIO, DefectSpec
from ghostshift.engine.simulate import (
    EV_CORRECTION_COMPLETE,
    EV_CORRECTION_START,
    EV_DEFECT_DETECTED,
    PHASE_A,
    PHASE_B,
    PHASE_D,
    simulate,
)
from ghostshift.engine.testkit import build_fixture

SPEC = NORMAL_SCENARIO


def _run(defects, r):
    spec, real = build_fixture(SPEC, defects, [])
    return simulate(spec, real, workers=r)


def _f2(r):
    return _run(
        [
            DefectSpec(10, 1, 1200),
            DefectSpec(11, 2, 3000),
            DefectSpec(12, 3, 1500),
        ],
        r,
    )


def _slot(tl, pid):
    p = tl.packages[pid - 1]
    return p.release_tick, p.worker, p.start, p.finish


# F2 releases: P10 = 48*10 = 480, P11 = 528, P12 = 576.
def test_f2_single_worker_fifo():
    # r = 1, one worker serves the queue in arrival order:
    #   P10: starts 480 (idle worker), finishes 480 + 1200 = 1680.
    #   P11: arrives 528, waits; starts 1680, finishes 1680 + 3000 = 4680.
    #   P12: arrives 576, waits; starts 4680, finishes 4680 + 1500 = 6180.
    # The line ends at 240000, far later than 6180, so T_finish = T_line.
    tl = _f2(1)
    assert _slot(tl, 10) == (480, 1, 480, 1680)
    assert _slot(tl, 11) == (528, 1, 1680, 4680)
    assert _slot(tl, 12) == (576, 1, 4680, 6180)
    assert tl.correction_load == 5700
    assert tl.t_line == tl.t_finish == units.IDEAL_LINE_TICKS


def test_f2_two_workers_lowest_idle_id():
    # r = 2:
    #   P10: starts 480 on worker 1 (lowest idle ID), finishes 1680.
    #   P11: arrives 528, worker 1 busy, worker 2 idle; starts 528 on worker 2,
    #        finishes 528 + 3000 = 3528.
    #   P12: arrives 576, both busy. Worker 1 frees first at 1680, so P12 starts 1680
    #        on worker 1 and finishes 1680 + 1500 = 3180.
    tl = _f2(2)
    assert _slot(tl, 10) == (480, 1, 480, 1680)
    assert _slot(tl, 11) == (528, 2, 528, 3528)
    assert _slot(tl, 12) == (576, 1, 1680, 3180)
    assert tl.correction_load == 5700
    assert tl.t_finish == units.IDEAL_LINE_TICKS


def test_f3_same_instant_free_then_queue():
    # P1 is released at 48 and starts at once on worker 1: finish 48 + 1200 = 1248.
    # P26 is released at 48 * 26 = 1248, the same instant. Phase (a) frees worker 1,
    # phase (b) queues P26, phase (d) assigns it, so P26 starts at 1248 with no gap
    # and finishes at 1248 + 1500 = 2748.
    tl = _run([DefectSpec(1, 1, 1200), DefectSpec(26, 2, 1500)], 1)
    assert _slot(tl, 1) == (48, 1, 48, 1248)
    assert _slot(tl, 26) == (1248, 1, 1248, 2748)
    assert tl.packages[25].start == tl.packages[0].finish

    at_tick = [(e.phase, e.type, e.package_id, e.worker_id) for e in tl.events if e.tick == 1248]
    assert at_tick == [
        (PHASE_A, EV_CORRECTION_COMPLETE, 1, 1),
        (PHASE_B, EV_DEFECT_DETECTED, 26, None),
        (PHASE_D, EV_CORRECTION_START, 26, 1),
    ]
    seqs = [e.seq for e in tl.events if e.tick == 1248]
    assert seqs == sorted(seqs)
