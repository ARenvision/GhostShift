"""Fixtures F4, F5, F6: Full_Stop and Production_Slowdown (task 7.4).

Depends on approved operating defaults PD-2 (line interval 48 ticks, ideal line
time 240,000 ticks) and PD-3 (Production_Slowdown at speed 1/2).
Requirements 6.3, 6.7-6.10, 6.15-6.17, 20.6, 23.5.

Common arithmetic [PD-2]: package k releases at 48 * k, so T0(k) = 48 k.
  line duration = 240,000 + full_stop + equivalent_slowdown_loss
  equivalent_slowdown_loss = D - D/2 = D/2 for a slowdown of D ticks [PD-3]
"""

from __future__ import annotations

from ghostshift.engine import units
from ghostshift.engine.config import NORMAL_SCENARIO, InterruptionSpec
from ghostshift.engine.metrics import metrics
from ghostshift.engine.simulate import (
    EV_INTERRUPTION_END,
    PHASE_A,
    PHASE_B,
    simulate,
)
from ghostshift.engine.testkit import build_fixture

STEP = NORMAL_SCENARIO.line_interval_ticks  # PD-2: 48
IDEAL = units.IDEAL_LINE_TICKS  # PD-2: 240,000


def _run(interruption):
    spec, real = build_fixture(NORMAL_SCENARIO, [], [interruption])
    tl = simulate(spec, real)
    return tl, metrics(tl, spec)


def _release(tl, package_id):
    return tl.packages[package_id - 1].release_tick


def test_f4_conveyor_jam_3000_after_package_1000():
    # Hand derivation [PD-2]:
    #   package 1,000 releases at 48 * 1,000 = 48,000; jam begins then (phase c).
    #   jam runs 48,000 .. 51,000 (3,000 ticks); no releases while stopped.
    #   no partial progress, so package 1,001 releases at 51,000 + 48 = 51,048.
    #   the remaining 4,000 packages keep the 48-tick spacing, so
    #   T_line = 240,000 + 3,000 = 243,000.
    #   full stop = 3,000; slowdown loss = 0.
    tl, m = _run(InterruptionSpec(1, 1000, "conveyor_jam", 3000))
    assert _release(tl, 1000) == 48_000
    jam = tl.interruptions[0]
    assert (jam.start, jam.end) == (48_000, 51_000)
    assert _release(tl, 1001) == 51_048
    assert tl.t_line == 243_000
    assert m.full_stop_ticks == 3000
    assert m.slowdown_loss_ticks == 0
    assert tl.t_line == IDEAL + m.full_stop_ticks + m.slowdown_loss_ticks


def test_f5_slowdown_6000_after_package_2000():
    # Hand derivation [PD-2, PD-3]:
    #   T0 = 48 * 2,000 = 96,000; D = 6,000; work during slowdown = 3,000
    #   = 62 * 48 + 24. Releases at T0 + 96 k for k = 1..62 (last at T0 + 5,952).
    #   Slowdown ends at T0 + 6,000 with 24 of 48 work ticks done, so package
    #   2,063 releases at T0 + 6,000 + 24 = T0 + 6,024.
    #   equivalent loss = 6,000 - 3,000 = 3,000; full stop = 0;
    #   T_line = 240,000 + 3,000 = 243,000.
    tl, m = _run(InterruptionSpec(1, 2000, "production_slowdown", 6000))
    t0 = _release(tl, 2000)
    assert t0 == 96_000
    for k in range(1, 63):
        assert _release(tl, 2000 + k) == t0 + 2 * STEP * k
    assert _release(tl, 2062) < t0 + 6000
    assert _release(tl, 2063) == t0 + 6000 + STEP // 2
    assert m.slowdown_loss_ticks == 3000
    assert m.full_stop_ticks == 0
    assert tl.t_line == 243_000
    assert tl.t_line == IDEAL + m.full_stop_ticks + m.slowdown_loss_ticks


def test_f6_slowdown_12000_ends_at_release_instant():
    # Hand derivation [PD-2, PD-3]:
    #   T0 = 96,000; D = 12,000; work during slowdown = 6,000 = 125 * 48 exactly.
    #   Releases at T0 + 96 k for k = 1..125; the 125th is at T0 + 12,000, which is
    #   the slowdown end tick. Releases 1..124 fall strictly inside the slowdown.
    #   After the end, work is on a package boundary, so the next release is
    #   at end + 48.
    #   equivalent loss = 12,000 - 6,000 = 6,000; T_line = 240,000 + 6,000 = 246,000.
    #   Requirement 23.5: at the end tick, phase (a) interruption_end precedes the
    #   phase (b) release of that package.
    tl, m = _run(InterruptionSpec(1, 2000, "production_slowdown", 12_000))
    t0 = _release(tl, 2000)
    end = t0 + 12_000
    assert tl.interruptions[0].end == end
    for k in range(1, 126):
        assert _release(tl, 2000 + k) == t0 + 2 * STEP * k
    assert sum(1 for k in range(2001, 2126) if _release(tl, k) <= end) == 125
    assert sum(1 for k in range(2001, 2126) if _release(tl, k) < end) == 124
    assert _release(tl, 2125) == end
    assert _release(tl, 2126) == end + STEP
    assert m.slowdown_loss_ticks == 6000
    assert m.full_stop_ticks == 0
    assert tl.t_line == 246_000
    assert tl.t_line == IDEAL + m.full_stop_ticks + m.slowdown_loss_ticks

    at_end = [e for e in tl.events if e.tick == end]
    end_ev = next(e for e in at_end if e.type == EV_INTERRUPTION_END)
    release_ev = next(e for e in at_end if e.package_id == 2125 and e.phase == PHASE_B)
    assert end_ev.phase == PHASE_A
    assert end_ev.seq < release_ev.seq
