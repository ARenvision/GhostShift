"""Property 33: speed invariance of the published event sequence (task 22.3, DDR-17).

Requirements 30.1, 30.2, 30.8, 30.9, 17.11, 20.15. Drives the real RunClock with a fake wall
clock through random speeds (including the Demo speed 500), speed changes, and pause/resume,
and checks that the events published through the committed cursor are exactly 1..N in order,
that each sample advances by the accrued whole ticks, and that the summary, staffing analysis,
event log, and realization hash equal those of the same seed played at speed 1.
"""

from __future__ import annotations

import json
import math
import tempfile
from fractions import Fraction
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from ghostshift.engine.units import TICKS_PER_SECOND
from ghostshift.persistence.db import connect
from ghostshift.persistence.repositories.analysis import AnalysisRepo
from ghostshift.persistence.repositories.summary import SummaryRepo
from ghostshift.services import playback
from ghostshift.services.clock import DEMO_SPEED, SPEEDS, RunClock
from ghostshift.services.plans import OUTCOMES, ForecastPair, ForecastRecord, ForecastValue, PlanService
from ghostshift.services.runs import RunService

SEEDS = (424242424242424242, 7, 2**63 + 11)
VOLATILE = {'id', 'run_id', 'created_at'}


class StubProvider:
    def forecast(self, history, window_length, spec):
        values = tuple(
            ForecastValue(o, 1.0, 2.0, 'count' if o == 'defect_count' else 'minutes') for o in OUTCOMES
        )
        return ForecastPair(
            neural=ForecastRecord('neural', 'unavailable', 'insufficient_history'),
            baseline=ForecastRecord('baseline', 'available', values=values),
        )


class FakeTime:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def _start(path: Path, seed: int):
    conn = connect(path)
    ids = PlanService(conn, StubProvider()).create_plan(5, 'baseline')
    RunService(conn, seed_source=lambda: seed).start(ids['run_id'])
    return conn, ids['run_id']


def _stable(row) -> dict:
    return {k: row[k] for k in row.keys() if k not in VOLATILE}


def _staffing(row) -> dict:
    # plan_vs_actual.plan_id names the per-run Plan (a new UUID each run); every analytical value is compared.
    out = _stable(row)
    result = json.loads(out['result_json'])
    result['plan_vs_actual'].pop('plan_id', None)
    out['result_json'] = result
    return out


def _event_key(e: dict) -> tuple:
    return (e['seq'], e['kind'], e['time_ticks'], e.get('package_id'), e.get('worker_id'))


def _play(path: Path, seed: int, steps: list[tuple[str, float, int]]) -> dict:
    """Play one Run through ``steps``, then at the Demo speed until T_finish; complete it."""
    playback.clear_cache()
    conn, run_id = _start(path, seed)
    try:
        ft = FakeTime()
        clock = RunClock(conn, time_source=ft)
        clock.start(run_id, run_task=False)
        tl = playback.load_timeline(conn, run_id)
        published: list[dict] = []
        pending = Fraction(0)
        speed = clock.speed
        clock_ticks = 0
        last_now = Fraction(ft.now)

        def sample() -> None:
            nonlocal clock_ticks, pending
            pending_before = pending
            s = clock.tick_once(ft.now)
            assert s is not None
            whole = math.floor(pending_before)
            expected = min(clock_ticks + whole, tl.t_finish)
            assert s['clock_ticks'] == expected
            assert s['clock_ticks'] <= tl.t_finish
            pending = Fraction(0) if expected == tl.t_finish else pending_before - whole
            clock_ticks = s['clock_ticks']
            last = published[-1]['seq'] if published else 0
            new = playback.events_after(conn, run_id, last)
            assert [e['seq'] for e in new] == list(range(last + 1, s['event_cursor'] + 1))
            assert all(e['time_ticks'] <= s['clock_ticks'] for e in new)
            published.extend(new)

        def advance(dt: float) -> None:
            # Model the clock from the same float wall readings it sees (Fraction(now) differences).
            nonlocal pending, last_now
            ft.now += dt
            moment = Fraction(ft.now)
            pending += (moment - last_now) * TICKS_PER_SECOND * speed
            last_now = moment

        queue = list(steps)
        while clock_ticks < tl.t_finish:
            action, dt, idx = queue.pop(0) if queue else ('speed', 60.0, SPEEDS.index(DEMO_SPEED))
            if action == 'speed':
                advance(dt)
                clock.set_speed(SPEEDS[idx], ft.now)
                speed = SPEEDS[idx]
                sample()
            elif action == 'pause':
                advance(dt)
                sample()
                if clock_ticks >= tl.t_finish:
                    break
                RunService(conn).pause(run_id)
                clock.stop()
                ft.now += dt  # paused wall time accrues nothing
                RunService(conn).resume(run_id)
                clock.start(run_id, run_task=False)
                speed = clock.speed
                pending = Fraction(0)
                last_now = Fraction(ft.now)
            else:
                advance(dt)
                sample()

        assert [e['seq'] for e in published] == list(range(1, len(tl.events) + 1))
        RunService(conn).complete(run_id)
        run = conn.execute('SELECT * FROM run WHERE id = ?', (run_id,)).fetchone()
        assert run['state'] == 'completed' and run['clock_ticks'] == tl.t_finish
        return {
            'events': [_event_key(e) for e in published],
            'summary': _stable(SummaryRepo(conn).get(run_id)),
            'staffing': _staffing(AnalysisRepo(conn).get_staffing_analysis(run_id)),
            'hash': run['realization_hash'],
        }
    finally:
        conn.close()


_REFERENCE: dict[int, dict] = {}


def _reference(seed: int) -> dict:
    if seed not in _REFERENCE:
        with tempfile.TemporaryDirectory() as d:
            # Speed 1 (real time) in steps of one wall-hour.
            _REFERENCE[seed] = _play(Path(d) / 'ref.sqlite3', seed, [('run', 3600.0, 0)] * 100)
    return _REFERENCE[seed]


step = st.tuples(
    st.sampled_from(['run', 'run', 'speed', 'pause']),
    st.floats(min_value=0.25, max_value=120.0, allow_nan=False, allow_infinity=False),
    st.integers(min_value=0, max_value=len(SPEEDS) - 1),
)


# Feature: ghostshift-production-intelligence, Property 33: Speed invariance of the published event sequence
@settings(max_examples=12, deadline=None, database=None)
@given(seed=st.sampled_from(SEEDS), steps=st.lists(step, min_size=1, max_size=40))
def test_published_events_and_outcomes_are_speed_invariant(seed, steps) -> None:
    with tempfile.TemporaryDirectory() as d:
        got = _play(Path(d) / 'run.sqlite3', seed, steps)
    ref = _reference(seed)
    assert got['events'] == ref['events']
    assert got['summary'] == ref['summary']
    assert got['staffing'] == ref['staffing']
    assert got['hash'] == ref['hash']


def test_demo_speed_plays_a_run_in_its_duration_over_500() -> None:
    """At 500 a run of T_finish ticks takes T_finish / (500 x 10) wall-seconds of clock time."""
    playback.clear_cache()
    with tempfile.TemporaryDirectory() as d:
        conn, run_id = _start(Path(d) / 'demo.sqlite3', SEEDS[0])
        try:
            ft = FakeTime()
            clock = RunClock(conn, time_source=ft)
            clock.start(run_id, run_task=False)
            clock.set_speed(DEMO_SPEED, ft.now)
            tl = playback.load_timeline(conn, run_id)
            expected = Fraction(tl.t_finish, DEMO_SPEED * TICKS_PER_SECOND)
            samples = 0
            while True:
                ft.now += 0.25
                samples += 1
                s = clock.tick_once(ft.now)
                if s['clock_ticks'] == tl.t_finish:
                    break
            assert abs(Fraction(samples, 4) - expected) <= Fraction(1, 4)
        finally:
            conn.close()