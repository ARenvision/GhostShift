"""Quick checks for engine/simulate.py (task 7.1). Full fixtures F2-F7 come later."""

from __future__ import annotations

from ghostshift.engine import units
from ghostshift.engine.config import NORMAL_SCENARIO, InterruptionSpec
from ghostshift.engine.realization import draw_realization
from ghostshift.engine.simulate import simulate, state_counts_at
from ghostshift.engine.testkit import build_fixture

SPEC = NORMAL_SCENARIO
STEP = SPEC.line_interval_ticks


def _run(interruptions):
    spec, real = build_fixture(SPEC, [], interruptions)
    return simulate(spec, real)


def test_zero_defect_no_interruptions():
    tl = _run([])
    assert tl.t_line == tl.t_finish == units.IDEAL_LINE_TICKS
    assert tl.correction_load == 0
    assert not tl.interruptions


def test_conveyor_jam_after_package_1000():
    tl = _run([InterruptionSpec(1, 1000, "conveyor_jam", 3000)])
    assert tl.t_line == units.IDEAL_LINE_TICKS + 3000
    assert tl.packages[1000].release_tick == tl.packages[999].release_tick + 3000 + STEP
    assert tl.interruptions[0].delay_ticks == 3000


def test_slowdown_6000_after_package_2000():
    tl = _run([InterruptionSpec(1, 2000, "production_slowdown", 6000)])
    t0 = tl.packages[1999].release_tick
    for k in range(1, 63):
        assert tl.packages[1999 + k].release_tick == t0 + 2 * STEP * k
    assert tl.packages[2062].release_tick == t0 + 6000 + STEP // 2
    assert tl.t_line == units.IDEAL_LINE_TICKS + 3000
    assert tl.interruptions[0].delay_ticks == 3000
    assert tl.interruptions[0].elapsed_ticks == 6000


def test_normal_draw_all_accepted():
    real = draw_realization(12345)
    tl = simulate(SPEC, real)
    assert state_counts_at(tl, tl.t_finish) == (0, SPEC.package_count, 0, 0)
    assert tl.t_finish <= units.SHIFT_TICKS or tl.t_finish >= tl.t_line
    assert tl.correction_load == sum(d.duration_ticks for d in real.defects)
    assert [e.seq for e in tl.events] == list(range(1, len(tl.events) + 1))
