"""Fixture F7: every simultaneous-event tie-break (task 7.5; Requirement 23, 20.25).

Event tuple: (seq, tick, phase, type, package_id, worker_id, interruption_id).
Phases: A=1 (corrections by worker ID, then recoveries by event ID), B=2 (releases),
C=3 (interruption begins), D=4 (queue head to the lowest idle worker).
All scenarios are Test_Configurations built with ``build_fixture`` (durations may be
out of the production range). Line interval is 100 ticks, so package k is released at
tick 100 * k unless a stop shifts it.

Scenario A (r = 2, n = 20, interval 100) covers cases 1, 2, 7 (and 6 via package 13).
  Defects: package 10 duration 3000, 11 duration 2900, 12 duration 500, 13 duration 400.
  Interruption 1: conveyor_jam after package 12, duration 2800.
  Hand derivation:
    t=1000  package 10 released, queued, worker 1 idle (lowest) -> w1, finish 1000+3000=4000.
    t=1100  package 11 released, w1 busy -> w2, finish 1100+2900=4000.
    t=1200  package 12 released and queued (both busy); jam begins (phase C), ends 1200+2800=4000.
            Line work stays at 1200 ticks while stopped.
    t=4000  Phase A: completion of 10 on w1, then 11 on w2 (case 1: ascending worker ID),
            then the jam recovery (case 2: completions before recoveries).
            Phase D: both workers idle, queue head is package 12 -> w1 (case 7: lowest idle
            worker), finish 4000+500=4500.
    t=4100  Next release is when work reaches 1300: 4000 + (1300-1200) = 4100. Package 13
            released, only w2 idle -> w2, finish 4100+400=4500.
    t=4500  Phase A: completion of 12 on w1, 13 on w2 (again ascending worker ID), then
            phase B: package 17 (released at 4000+(1700-1200)=4500) is accepted.
  Packages 14..20 release at 4200, 4300, 4400, 4500 (17), 4600, 4700, 4800.

Scenario B (r = 1, n = 10) covers case 6 (same-instant free-then-queue).
  Defect 1 duration 300 (released 100, runs 100..400). Defect 4 duration 200, released 400.
  t=400: Phase A completes package 1 (worker 1 free), phase B detects package 4 and queues
  it, phase D gives it to worker 1 with no gap, finish 600.

Scenario C (r = 1, n = 12) covers case 5 (FIFO with ascending package ID).
  Defect 1 duration 1000 (100..1100). Defects 2, 3, 4 duration 50, defect 11 duration 50.
  Queue after t=1100: 2 (arr 200), 3 (300), 4 (400), 11 (1100). Starts: 2 at 1100 (finish
  1150), 3 at 1150 (1200), 4 at 1200 (1250), 11 at 1250 (1300). At t=1200 package 12 is
  released (phase B) after completion of 3 (phase A) and before the start of 4 (phase D).

Not reachable (documented, asserted below):
  Case 3 (several releases at one tick): the work ledger releases package k when work
  reaches interval * k, the interval is a positive integer, and a slowdown speed is below 1,
  so at most one package is released per tick. Releases in phase B are therefore always in
  ascending package ID because the IDs are consecutive in time.
  Case 4 (several interruption begins at one tick): each Interruption is triggered by its
  own checkpoint package, only one package is released per tick, and overlapping
  interruptions are rejected. So begins at one tick cannot happen; begins are asserted
  in ascending event ID order at distinct ticks.
  Case 5 arrival ties: arrivals are release ticks, which are distinct (see case 3), so the
  package ID tie-break is never needed beyond FIFO order; the ascending ID order is asserted.
"""

from __future__ import annotations

from ghostshift.engine.config import DefectSpec, InterruptionSpec, ScenarioSpec
from ghostshift.engine.simulate import (
    EV_CORRECTION_COMPLETE as COMPLETE,
    EV_CORRECTION_START as START,
    EV_DEFECT_DETECTED as DETECT,
    EV_INTERRUPTION_BEGIN as BEGIN,
    EV_INTERRUPTION_END as END,
    EV_PACKAGE_ACCEPTED as ACCEPT,
    simulate,
)
from ghostshift.engine.testkit import build_fixture

A, B, C, D = 1, 2, 3, 4


def _events(tl):
    return [
        (e.seq, e.tick, e.phase, e.type, e.package_id, e.worker_id, e.interruption_id)
        for e in tl.events
    ]


def _acc(seq, tick, pkg):
    return (seq, tick, B, ACCEPT, pkg, None, None)


def _run(n, interval, defects, interruptions, r):
    spec = ScenarioSpec(package_count=n, line_interval_ticks=interval)
    spec, real = build_fixture(
        spec, [DefectSpec(p, 1, d) for p, d in defects], interruptions
    )
    return simulate(spec, real, workers=r)


def test_f7_scenario_a_completions_recovery_and_lowest_worker():
    tl = _run(
        20,
        100,
        [(10, 3000), (11, 2900), (12, 500), (13, 400)],
        [InterruptionSpec(1, 12, "conveyor_jam", 2800)],
        2,
    )
    expected = [_acc(k, 100 * k, k) for k in range(1, 10)] + [
        (10, 1000, B, DETECT, 10, None, None),
        (11, 1000, D, START, 10, 1, None),
        (12, 1100, B, DETECT, 11, None, None),
        (13, 1100, D, START, 11, 2, None),
        (14, 1200, B, DETECT, 12, None, None),
        (15, 1200, C, BEGIN, 12, None, 1),
        (16, 4000, A, COMPLETE, 10, 1, None),
        (17, 4000, A, COMPLETE, 11, 2, None),
        (18, 4000, A, END, None, None, 1),
        (19, 4000, D, START, 12, 1, None),
        (20, 4100, B, DETECT, 13, None, None),
        (21, 4100, D, START, 13, 2, None),
        _acc(22, 4200, 14),
        _acc(23, 4300, 15),
        _acc(24, 4400, 16),
        (25, 4500, A, COMPLETE, 12, 1, None),
        (26, 4500, A, COMPLETE, 13, 2, None),
        _acc(27, 4500, 17),
        _acc(28, 4600, 18),
        _acc(29, 4700, 19),
        _acc(30, 4800, 20),
    ]
    assert _events(tl) == expected
    by_pkg = {p.package_id: p for p in tl.packages}
    assert (by_pkg[10].worker, by_pkg[10].start, by_pkg[10].finish) == (1, 1000, 4000)
    assert (by_pkg[11].worker, by_pkg[11].start, by_pkg[11].finish) == (2, 1100, 4000)
    assert (by_pkg[12].worker, by_pkg[12].start, by_pkg[12].finish) == (1, 4000, 4500)
    assert (by_pkg[13].worker, by_pkg[13].start, by_pkg[13].finish) == (2, 4100, 4500)
    assert tl.t_line == tl.t_finish == 4800


def test_f7_scenario_b_freed_worker_takes_package_queued_same_tick():
    tl = _run(10, 100, [(1, 300), (4, 200)], [], 1)
    expected = [
        (1, 100, B, DETECT, 1, None, None),
        (2, 100, D, START, 1, 1, None),
        _acc(3, 200, 2),
        _acc(4, 300, 3),
        (5, 400, A, COMPLETE, 1, 1, None),
        (6, 400, B, DETECT, 4, None, None),
        (7, 400, D, START, 4, 1, None),
        _acc(8, 500, 5),
        (9, 600, A, COMPLETE, 4, 1, None),
        _acc(10, 600, 6),
        _acc(11, 700, 7),
        _acc(12, 800, 8),
        _acc(13, 900, 9),
        _acc(14, 1000, 10),
    ]
    assert _events(tl) == expected
    p4 = tl.packages[3]
    assert (p4.start, p4.finish) == (400, 600)


def test_f7_scenario_c_fifo_order_by_arrival_then_package_id():
    tl = _run(12, 100, [(1, 1000), (2, 50), (3, 50), (4, 50), (11, 50)], [], 1)
    expected = [
        (1, 100, B, DETECT, 1, None, None),
        (2, 100, D, START, 1, 1, None),
        (3, 200, B, DETECT, 2, None, None),
        (4, 300, B, DETECT, 3, None, None),
        (5, 400, B, DETECT, 4, None, None),
        _acc(6, 500, 5),
        _acc(7, 600, 6),
        _acc(8, 700, 7),
        _acc(9, 800, 8),
        _acc(10, 900, 9),
        _acc(11, 1000, 10),
        (12, 1100, A, COMPLETE, 1, 1, None),
        (13, 1100, B, DETECT, 11, None, None),
        (14, 1100, D, START, 2, 1, None),
        (15, 1150, A, COMPLETE, 2, 1, None),
        (16, 1150, D, START, 3, 1, None),
        (17, 1200, A, COMPLETE, 3, 1, None),
        _acc(18, 1200, 12),
        (19, 1200, D, START, 4, 1, None),
        (20, 1250, A, COMPLETE, 4, 1, None),
        (21, 1250, D, START, 11, 1, None),
        (22, 1300, A, COMPLETE, 11, 1, None),
    ]
    assert _events(tl) == expected
    starts = [e.package_id for e in tl.events if e.type == START]
    assert starts == sorted(starts)


def test_f7_releases_and_begins_are_never_simultaneous():
    """Cases 3 and 4 are not reachable: one release per tick, one begin per tick."""
    tl = _run(
        10,
        1,
        [],
        [
            InterruptionSpec(1, 3, "conveyor_jam", 2),
            InterruptionSpec(2, 5, "scanner_outage", 2),
        ],
        1,
    )
    release_ticks = [p.release_tick for p in tl.packages]
    assert release_ticks == sorted(set(release_ticks))
    begins = [e for e in tl.events if e.type == BEGIN]
    assert [e.interruption_id for e in begins] == [1, 2]
    assert [e.tick for e in begins] == [3, 7]
    assert len({e.tick for e in begins}) == len(begins)
