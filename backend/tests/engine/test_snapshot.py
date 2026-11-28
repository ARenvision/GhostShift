"""Checks for engine/snapshot.py (task 7.2)."""

from __future__ import annotations

from ghostshift.engine.config import NORMAL_SCENARIO, DefectSpec, InterruptionSpec
from ghostshift.engine.realization import draw_realization
from ghostshift.engine.simulate import simulate, state_counts_at
from ghostshift.engine.snapshot import accepted_at, snapshot
from ghostshift.engine.testkit import build_fixture

SPEC = NORMAL_SCENARIO
N = SPEC.package_count
STEP = SPEC.line_interval_ticks


def test_before_first_release_is_consistent():
    tl = simulate(*build_fixture(SPEC, [], []))
    for t in (-1, 0):
        s = snapshot(tl, t)
        assert s.state_counts == (N, 0, 0, 0)
        assert s.processed == 0 and s.queue == () and s.workers == ()
        assert s.line_state == "running" and s.interruptions_started == 0


def test_at_finish_all_accepted_queue_empty():
    real = draw_realization(12345)
    tl = simulate(SPEC, real)
    s = snapshot(tl, tl.t_finish)
    assert s.state_counts == (0, N, 0, 0)
    assert s.processed == N and s.queue == () and s.queue_length == 0 and s.workers == ()
    assert s.defects_detected == s.corrections_completed == len(real.defects)
    assert sum(s.by_category) == len(real.defects)
    assert s.work_discovered_ticks == s.work_completed_ticks == tl.correction_load
    assert accepted_at(tl, tl.t_finish) == N


def test_counts_sum_and_match_state_counts_at():
    tl = simulate(SPEC, draw_realization(777))
    last = tl.t_finish
    for t in range(-5, last + STEP, max(1, last // 997)):
        s = snapshot(tl, t)
        assert sum(s.state_counts) == N
        assert s.state_counts == state_counts_at(tl, t)
        assert s.queue_length == s.queued == len(s.queue)
        assert len(s.workers) == s.in_service


def test_release_tick_included():
    spec, real = build_fixture(SPEC, [DefectSpec(2, 3, 1200)], [])
    tl = simulate(spec, real)
    r1, r2 = tl.packages[0].release_tick, tl.packages[1].release_tick
    assert snapshot(tl, r1 - 1).processed == 0
    assert snapshot(tl, r1).state_counts == (N - 1, 1, 0, 0)
    s = snapshot(tl, r2)
    assert s.processed == 2 and s.defects_detected == 1 and s.by_category[2] == 1
    assert s.in_service == 1 and s.workers[0].package_id == 2  # assigned at the same instant
    assert s.work_discovered_ticks == 1200 and s.work_completed_ticks == 0
    fin = tl.packages[1].finish
    assert snapshot(tl, fin - 1).in_service == 1
    done = snapshot(tl, fin)  # a correction finishing at the tick is included
    assert done.corrections_completed == 1 and done.work_completed_ticks == 1200
    assert accepted_at(tl, fin) == done.accepted


def test_queue_order_with_one_worker():
    spec, real = build_fixture(
        SPEC, [DefectSpec(10, 1, 3000), DefectSpec(11, 1, 3000), DefectSpec(12, 2, 3000)], []
    )
    tl = simulate(spec, real, workers=1)
    s = snapshot(tl, tl.packages[11].release_tick)
    assert s.queue == (11, 12) and s.in_service == 1 and s.workers[0].package_id == 10


def test_slowdown_line_state_and_interruption_counts():
    spec, real = build_fixture(SPEC, [], [InterruptionSpec(1, 2000, "production_slowdown", 6000)])
    tl = simulate(spec, real)
    t0 = tl.packages[1999].release_tick
    s = snapshot(tl, t0)
    assert s.line_state == "slowdown" and s.active_interruption_id == 1
    assert s.interruptions_started == 1
    assert snapshot(tl, t0 - 1).interruptions_started == 0
    after = snapshot(tl, t0 + 6000)
    assert after.line_state == "running" and after.active_interruption_id is None
    assert after.interruptions_started == 1


def test_full_stop_line_state():
    spec, real = build_fixture(SPEC, [], [InterruptionSpec(1, 1000, "conveyor_jam", 3000)])
    tl = simulate(spec, real)
    t0 = tl.packages[999].release_tick
    assert snapshot(tl, t0 + 1).line_state == "stopped"
    assert snapshot(tl, t0 + 3000).line_state == "running"
