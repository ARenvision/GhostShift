# Feature: ghostshift-production-intelligence, Property 9: Same-instant ordering is deterministic and mode-independent
"""Property 9 (Requirements 23.1-23.8, 23.10, 6.18, 11.12, 20.25).

Fixtures use small line intervals and correction/interruption durations that are
multiples of the interval, so corrections finish on release ticks and on
interruption end ticks, and several workers finish together.
"""

from __future__ import annotations

import json
from dataclasses import asdict

from hypothesis import given, settings
from hypothesis import strategies as st

from ghostshift.engine.config import (
    SLOWDOWN_KIND,
    DefectSpec,
    InterruptionSpec,
    ScenarioSpec,
)
from ghostshift.engine.simulate import (
    EV_CORRECTION_COMPLETE,
    EV_CORRECTION_START,
    EV_DEFECT_DETECTED,
    EV_INTERRUPTION_BEGIN,
    EV_INTERRUPTION_END,
    EV_PACKAGE_ACCEPTED,
    PHASE_A,
    PHASE_B,
    PHASE_C,
    PHASE_D,
    InterruptionRecord,
    PackageRecord,
    Timeline,
    TimelineEvent,
    simulate,
)
from ghostshift.engine.snapshot import snapshot
from ghostshift.engine.testkit import build_fixture

SETTINGS = settings(max_examples=100, deadline=None, database=None)

KINDS = ("conveyor_jam", "scanner_outage", "equipment_stoppage", SLOWDOWN_KIND)


@st.composite
def fixtures(draw):
    interval = draw(st.integers(2, 6))
    n = draw(st.integers(4, 30))
    workers = draw(st.integers(1, 3))
    spec = ScenarioSpec(
        package_count=n, line_interval_ticks=interval, correction_workers=workers
    )
    multiple = st.integers(1, 4).map(lambda m: m * interval)
    duration = st.one_of(multiple, st.integers(1, 20))
    ids = draw(st.lists(st.integers(1, n), unique=True, max_size=n))
    defects = [
        DefectSpec(pid, draw(st.integers(1, 8)), draw(duration)) for pid in ids
    ]
    # Interruptions: durations are even (slowdown speed 1/2) and mostly multiples of
    # 2 * interval so that ends coincide with releases and correction finishes.
    even = st.one_of(
        st.integers(1, 4).map(lambda m: 2 * m * interval),
        st.integers(1, 10).map(lambda m: 2 * m),
    )
    interruptions: list[InterruptionSpec] = []
    checkpoint = 0
    for event_id in range(1, draw(st.integers(0, 3)) + 1):
        lo = checkpoint + 1
        if lo > n:
            break
        checkpoint = draw(st.integers(lo, min(n, lo + 3)))
        kind = draw(st.sampled_from(KINDS))
        d = draw(even)
        interruptions.append(InterruptionSpec(event_id, checkpoint, kind, d))
        # Leave room so a slowdown is over before the next checkpoint releases.
        checkpoint += d // interval + 1
    return build_fixture(spec, defects, interruptions)


def _phase_of(ev: TimelineEvent) -> int:
    return {
        EV_CORRECTION_COMPLETE: PHASE_A,
        EV_INTERRUPTION_END: PHASE_A,
        EV_PACKAGE_ACCEPTED: PHASE_B,
        EV_DEFECT_DETECTED: PHASE_B,
        EV_INTERRUPTION_BEGIN: PHASE_C,
        EV_CORRECTION_START: PHASE_D,
    }[ev.type]


def _probe_ticks(tl: Timeline) -> list[int]:
    ticks = {0, tl.t_finish + 1, tl.t_finish + 1000}
    for ev in tl.events:
        ticks.update((ev.tick - 1, ev.tick, ev.tick + 1))
    return sorted(t for t in ticks if t >= 0)


def _timeline_to_json(tl: Timeline) -> str:
    return json.dumps(
        {
            "package_count": tl.package_count,
            "workers": tl.workers,
            "packages": [asdict(p) for p in tl.packages],
            "events": [asdict(e) for e in tl.events],
            "interruptions": [asdict(i) for i in tl.interruptions],
            "t_line": tl.t_line,
            "t_finish": tl.t_finish,
            "correction_load": tl.correction_load,
        }
    )


def _timeline_from_json(text: str) -> Timeline:
    d = json.loads(text)
    return Timeline(
        package_count=d["package_count"],
        workers=d["workers"],
        packages=tuple(PackageRecord(**p) for p in d["packages"]),
        events=tuple(TimelineEvent(**e) for e in d["events"]),
        interruptions=tuple(InterruptionRecord(**i) for i in d["interruptions"]),
        t_line=d["t_line"],
        t_finish=d["t_finish"],
        correction_load=d["correction_load"],
    )


@SETTINGS
@given(fixtures())
def test_same_instant_ordering(fx):
    spec, real = fx
    tl = simulate(spec, real)
    events = tl.events

    # seq strictly increasing; ticks non-decreasing; phases ordered within a tick.
    for prev, cur in zip(events, events[1:], strict=False):
        assert cur.seq > prev.seq
        assert cur.tick >= prev.tick
        if cur.tick == prev.tick:
            assert cur.phase >= prev.phase
    for ev in events:
        assert ev.phase == _phase_of(ev)

    by_tick: dict[int, list[TimelineEvent]] = {}
    for ev in events:
        by_tick.setdefault(ev.tick, []).append(ev)

    busy: dict[int, int] = {}  # worker -> package currently in service
    next_start_pkg_ids = [d.package_id for d in real.defects]  # FIFO = ascending ID
    started: list[int] = []
    for tick in sorted(by_tick):
        group = by_tick[tick]
        a = [e for e in group if e.phase == PHASE_A]
        b = [e for e in group if e.phase == PHASE_B]
        c = [e for e in group if e.phase == PHASE_C]
        d = [e for e in group if e.phase == PHASE_D]

        completes = [e for e in a if e.type == EV_CORRECTION_COMPLETE]
        ends = [e for e in a if e.type == EV_INTERRUPTION_END]
        assert a == completes + ends
        assert [e.worker_id for e in completes] == sorted(e.worker_id for e in completes)
        assert [e.interruption_id for e in ends] == sorted(e.interruption_id for e in ends)
        assert [e.package_id for e in b] == sorted(e.package_id for e in b)
        assert [e.interruption_id for e in c] == sorted(e.interruption_id for e in c)

        for e in completes:
            assert busy.pop(e.worker_id) == e.package_id
        for e in d:
            idle = [w for w in range(1, tl.workers + 1) if w not in busy]
            assert idle and e.worker_id == idle[0]
            busy[e.worker_id] = e.package_id
            started.append(e.package_id)
    assert started == next_start_pkg_ids[: len(started)]
    assert not busy


@SETTINGS
@given(fixtures())
def test_determinism(fx):
    spec, real = fx
    assert simulate(spec, real) == simulate(spec, real)


@SETTINGS
@given(fixtures(), st.randoms(use_true_random=False))
def test_mode_independent_snapshots(fx, rnd):
    spec, real = fx
    probe = _probe_ticks(simulate(spec, real))
    shuffled = list(probe)
    rnd.shuffle(shuffled)
    for order in (probe, probe[::-1], shuffled):
        walker = simulate(spec, real)  # one fresh Timeline per traversal
        for t in order:
            fresh = simulate(spec, real)  # fresh Timeline per query
            assert snapshot(walker, t) == snapshot(fresh, t)


@SETTINGS
@given(fixtures())
def test_stop_serialize_resume_equality(fx):
    spec, real = fx
    original = simulate(spec, real)
    restored = _timeline_from_json(_timeline_to_json(original))
    resimulated = simulate(spec, real)
    assert restored == original
    assert resimulated == original
    for t in _probe_ticks(original):
        expected = snapshot(original, t)
        assert snapshot(restored, t) == expected
        assert snapshot(resimulated, t) == expected
