"""Property test for package conservation and state exclusivity.

Feature: ghostshift-production-intelligence, Property 1: Package conservation and state exclusivity

**Validates: Requirements 2.1, 4.1, 4.2, 4.3, 4.4, 4.5, 4.6, 4.7, 4.8, 4.9, 4.10, 4.11, 20.2**

Ticks are sampled (event ticks, their neighbours, 0, T_line, T_finish and random
ticks) instead of checking every tick of a 5,000-package simulation.
"""

from __future__ import annotations

from dataclasses import replace

from hypothesis import given, settings, strategies as st

from ghostshift.engine import units
from ghostshift.engine.config import (
    INTERRUPTION_SECONDS_RANGES,
    NORMAL_SCENARIO,
    DefectSpec,
    InterruptionSpec,
)
from ghostshift.engine.realization import draw_realization
from ghostshift.engine.simulate import Timeline, simulate, state_counts_at
from ghostshift.engine.snapshot import accepted_at, snapshot
from ghostshift.engine.testkit import build_fixture

seeds = st.integers(0, 2**128 - 1)
KINDS = tuple(INTERRUPTION_SECONDS_RANGES)
CHECKPOINTS = (100, 350, 600)  # spaced so interruptions never overlap


@st.composite
def fixtures(draw):
    n = draw(st.integers(100, 700))
    spec = replace(NORMAL_SCENARIO, package_count=n)
    ids = draw(st.lists(st.integers(1, n), unique=True, max_size=15))
    defects = [
        DefectSpec(i, draw(st.integers(1, 8)), draw(st.integers(1, 6000))) for i in ids
    ]
    cps = [c for c in CHECKPOINTS if c <= n]
    chosen = sorted(draw(st.lists(st.sampled_from(cps), unique=True, max_size=len(cps))))
    interruptions = []
    for event_id, cp in enumerate(chosen, start=1):
        kind = draw(st.sampled_from(KINDS))
        lo, hi = INTERRUPTION_SECONDS_RANGES[kind]
        seconds = draw(st.integers(lo, hi))
        interruptions.append(InterruptionSpec(event_id, cp, kind, units.seconds_to_ticks(seconds)))
    r = draw(st.integers(1, 4))
    spec, real = build_fixture(spec, defects, interruptions)
    return spec, real, r


def _sample_ticks(tl: Timeline, extra: list[int]) -> list[int]:
    event_ticks = sorted({e.tick for e in tl.events})
    step = max(1, len(event_ticks) // 25)
    picked = event_ticks[::step]
    sample = {0, tl.t_line, tl.t_finish, tl.t_finish + 1, tl.t_line - 1, *extra}
    for t in picked:
        sample.update((t - 1, t, t + 1))
    sample.update(
        t for e in tl.events if e.type in ("correction_start", "correction_complete") for t in (e.tick,)
    )
    return sorted(t for t in sample if t >= 0)


def _check(tl: Timeline, extra: list[int]) -> None:
    n = tl.package_count
    assert [p.package_id for p in tl.packages] == list(range(1, n + 1))
    assert len({p.package_id for p in tl.packages}) == n

    sample = _sample_ticks(tl, extra)
    # completion ticks and shift end are included via t_finish; add 288,000 inclusive
    sample.append(units.SHIFT_TICKS)
    for t in sorted(set(sample)):
        awaiting, accepted, queued, in_service = state_counts_at(tl, t)
        assert min(awaiting, accepted, queued, in_service) >= 0
        assert awaiting + accepted + queued + in_service == n

        # exactly one state per package, derived independently
        released = [p for p in tl.packages if p.release_tick <= t]
        exp_awaiting = n - len(released)
        exp_accepted = sum(
            1 for p in released if not p.affected or (p.finish is not None and p.finish <= t)
        )
        exp_in_service = sum(
            1
            for p in released
            if p.affected
            and p.start is not None
            and p.start <= t
            and (p.finish is None or p.finish > t)
        )
        exp_queued = len(released) - exp_accepted - exp_in_service
        assert (awaiting, accepted, queued, in_service) == (
            exp_awaiting,
            exp_accepted,
            exp_queued,
            exp_in_service,
        )

        snap = snapshot(tl, t)
        assert snap.state_counts == (awaiting, accepted, queued, in_service)
        assert accepted_at(tl, t) == accepted
        # processed = released; detected defects = affected packages released
        assert snap.processed == len(released) == n - awaiting
        assert snap.defects_detected == sum(1 for p in released if p.affected)
        assert snap.queue_length == queued == len(snap.queue)
        assert len(snap.workers) == in_service

    done = snapshot(tl, tl.t_finish)
    assert done.processed == n
    assert done.accepted == n
    assert done.queue_length == 0
    assert state_counts_at(tl, tl.t_finish) == (0, n, 0, 0)


@settings(max_examples=50, deadline=None, database=None)
@given(seeds, st.integers(1, 4), st.lists(st.integers(0, 300_000), max_size=10))
def test_conservation_realizations(seed: int, r: int, extra: list[int]) -> None:
    real = draw_realization(seed)
    tl = simulate(NORMAL_SCENARIO, real, workers=r)
    assert tl.package_count == 5000
    _check(tl, extra)


@settings(max_examples=100, deadline=None, database=None)
@given(fixtures(), st.lists(st.integers(0, 120_000), max_size=10))
def test_conservation_fixtures(fx, extra: list[int]) -> None:
    spec, real, r = fx
    tl = simulate(spec, real, workers=r)
    assert tl.package_count == spec.package_count
    _check(tl, extra)
