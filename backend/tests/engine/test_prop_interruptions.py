"""Property test for interruption realization structure.

Feature: ghostshift-production-intelligence, Property 3: Interruption realization structure

**Validates: Requirements 6.1, 6.2, 6.3, 6.4, 6.5, 6.6, 6.13, 6.14, 23.9**
"""

from __future__ import annotations

from hypothesis import given, settings, strategies as st

from ghostshift.engine import units
from ghostshift.engine.config import (
    AFFECTED_COUNT_RANGE,
    CHECKPOINT_PACKAGES,
    INTERRUPTION_KINDS,
    INTERRUPTION_SECONDS_RANGES,
    INTERRUPTION_TICK_RANGES,
)
from ghostshift.engine.realization import draw_realization

KINDS = {"conveyor_jam", "scanner_outage", "equipment_stoppage", "production_slowdown"}
EXPECTED_RANGES_TICKS = {
    "conveyor_jam": (3000, 7200),
    "scanner_outage": (1800, 4800),
    "equipment_stoppage": (4800, 9000),
    "production_slowdown": (6000, 12000),
}
EXPECTED_RANGES_S = {
    "conveyor_jam": (300, 720),
    "scanner_outage": (180, 480),
    "equipment_stoppage": (480, 900),
    "production_slowdown": (600, 1200),
}

seeds = st.integers(0, 2**128 - 1)


@settings(max_examples=200, deadline=None, database=None)
@given(seeds)
def test_interruption_structure(seed: int) -> None:
    # all four approved types preserved, none missing
    assert set(INTERRUPTION_KINDS) == KINDS
    for kind in KINDS:
        assert tuple(INTERRUPTION_TICK_RANGES[kind]) == EXPECTED_RANGES_TICKS[kind]

    real = draw_realization(seed)
    ints = real.interruptions

    assert 0 <= len(ints) <= 4

    # at most one per checkpoint, ascending, from the four checkpoints
    cps = [e.checkpoint_package for e in ints]
    assert all(c in (1000, 2000, 3000, 4000) for c in cps)
    assert tuple(CHECKPOINT_PACKAGES) == (1000, 2000, 3000, 4000)
    assert len(set(cps)) == len(cps)
    assert cps == sorted(cps)

    # event IDs exactly 1..k in checkpoint order
    assert [e.event_id for e in ints] == list(range(1, len(ints) + 1))

    for e in ints:
        assert e.kind in KINDS
        lo, hi = EXPECTED_RANGES_S[e.kind]
        assert INTERRUPTION_SECONDS_RANGES[e.kind] == (lo, hi)
        tlo, thi = INTERRUPTION_TICK_RANGES[e.kind]
        assert tlo <= e.duration_ticks <= thi
        xlo, xhi = EXPECTED_RANGES_TICKS[e.kind]
        assert xlo <= e.duration_ticks <= xhi
        # whole seconds
        assert e.duration_ticks % units.TICKS_PER_SECOND == 0


@settings(max_examples=200, deadline=None, database=None)
@given(seeds)
def test_interruptions_separate_from_defects(seed: int) -> None:
    real = draw_realization(seed)
    lo, hi = AFFECTED_COUNT_RANGE
    # Defect count is in its own range and is not incremented by interruptions.
    assert lo <= len(real.defects) <= hi
    assert len({d.package_id for d in real.defects}) == len(real.defects)
    # Interruptions carry no package-defect identity: counts are independent.
    assert len(real.interruptions) <= 4
    assert not any(hasattr(e, "category") for e in real.interruptions)
    # Redrawing is deterministic for the same seed.
    again = draw_realization(seed)
    assert len(again.interruptions) == len(real.interruptions)
    assert len(again.defects) == len(real.defects)
