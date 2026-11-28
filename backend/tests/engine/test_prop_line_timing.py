"""Property test for line timing identity and interruption behavior [PD-2, PD-3].

Feature: ghostshift-production-intelligence, Property 6: Line timing identity and interruption behavior

**Validates: Requirements 6.7, 6.8, 6.9, 6.10, 6.15, 6.16, 6.17, 20.6, 23.11**
"""

from __future__ import annotations

from hypothesis import given, settings, strategies as st

from ghostshift.engine import units
from ghostshift.engine.config import (
    CHECKPOINT_PACKAGES,
    INTERRUPTION_SECONDS_RANGES,
    NORMAL_SCENARIO,
    SLOWDOWN_KIND,
    InterruptionSpec,
)
from ghostshift.engine.metrics import metrics
from ghostshift.engine.realization import draw_realization
from ghostshift.engine.simulate import simulate
from ghostshift.engine.testkit import build_fixture

STEP = NORMAL_SCENARIO.line_interval_ticks  # PD-2: 48
SLOW_STEP = 2 * STEP  # PD-3: speed 1/2


def _check(spec, real) -> None:
    tl = simulate(spec, real)
    m = metrics(tl, spec)
    rel = [p.release_tick for p in tl.packages]  # package k is packages[k-1]
    assert len(rel) == spec.package_count
    assert all(type(x) is int for x in rel)
    assert all(b > a for a, b in zip(rel, rel[1:]))

    stops = [i for i in tl.interruptions if i.kind != SLOWDOWN_KIND]
    slows = [i for i in tl.interruptions if i.kind == SLOWDOWN_KIND]

    # Identity; loss = sum(elapsed * (1 - 1/2)).
    full_stop = sum(i.elapsed_ticks for i in stops)
    loss_expected = sum(i.elapsed_ticks for i in slows) // 2
    assert 2 * loss_expected == sum(i.elapsed_ticks for i in slows)
    assert m.slowdown_loss_ticks == loss_expected
    assert tl.t_line == units.IDEAL_LINE_TICKS + m.full_stop_ticks + m.slowdown_loss_ticks
    assert tl.t_line == rel[-1]

    # Distinct metrics.
    assert m.full_stop_ticks == full_stop
    assert m.slowdown_elapsed_ticks == sum(i.elapsed_ticks for i in slows)
    assert "full_stop_ticks" in m.to_json() and "slowdown_loss_ticks" in m.to_json()
    assert "slowdown_elapsed_ticks" in m.to_json()

    # Each interruption begins at its checkpoint package's release tick.
    assert len(tl.interruptions) == len(real.interruptions)
    for rec, item in zip(tl.interruptions, real.interruptions):
        assert rec.checkpoint_package == item.checkpoint_package
        assert rec.start == rel[item.checkpoint_package - 1]
        assert rec.end == rec.start + item.duration_ticks

    # No release strictly inside a full stop.
    for s in stops:
        assert not any(s.start < r < s.end for r in rel)

    ivs = [(i.start, i.end, i.kind == SLOWDOWN_KIND) for i in tl.interruptions]
    for k in range(len(rel) - 1):
        a, b = rel[k], rel[k + 1]
        gap = b - a
        touching = [iv for iv in ivs if not (iv[1] <= a or iv[0] >= b)]
        if not touching:
            assert gap == STEP  # nominal spacing, including after an interruption
            continue
        for s, e, is_slow in touching:
            # Both releases inside one slowdown: spacing 2 x interval.
            if is_slow and s <= a and b <= e:
                assert gap == SLOW_STEP


kinds = st.sampled_from(sorted(INTERRUPTION_SECONDS_RANGES))


@st.composite
def interruption_fixtures(draw):
    chosen = draw(st.lists(st.sampled_from(CHECKPOINT_PACKAGES), unique=True, max_size=4))
    items = []
    for n, cp in enumerate(sorted(chosen), start=1):
        kind = draw(kinds)
        lo, hi = INTERRUPTION_SECONDS_RANGES[kind]
        secs = draw(st.integers(lo, hi))
        items.append(InterruptionSpec(n, cp, kind, units.seconds_to_ticks(secs)))
    return items


@settings(max_examples=100, deadline=None, database=None)
@given(st.integers(0, 2**128 - 1))
def test_line_timing_random_realizations(seed: int) -> None:
    real = draw_realization(seed)
    _check(NORMAL_SCENARIO, real)


@settings(max_examples=100, deadline=None, database=None)
@given(interruption_fixtures())
def test_line_timing_interruption_only_fixtures(items) -> None:
    spec, real = build_fixture(NORMAL_SCENARIO, [], items)
    assert len(real.interruptions) == len(items)
    _check(spec, real)
