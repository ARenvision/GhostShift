"""Completion when playback reaches T_finish (task 22.2, DDR-17).

A Run played to T_finish by the clock completes through the same T3 as immediate finish, the
summary and staffing analysis exist, and open streams are woken. Requirements 17.6, 17.13, 30.7.
"""

from __future__ import annotations

import asyncio

from ghostshift.api.clock_host import ClockHost
from ghostshift.persistence.db import connect
from ghostshift.persistence.repositories import RunRepo
from ghostshift.persistence.repositories.analysis import AnalysisRepo
from ghostshift.persistence.repositories.summary import SummaryRepo
from ghostshift.services import playback
from ghostshift.services.clock import DEMO_SPEED
from ghostshift.services.plans import OUTCOMES, ForecastPair, ForecastRecord, ForecastValue, PlanService
from ghostshift.services.runs import RunService


class StubProvider:
    def forecast(self, history, window_length, spec):
        values = tuple(
            ForecastValue(o, 1.0, 2.0, 'count' if o == 'defect_count' else 'minutes') for o in OUTCOMES
        )
        return ForecastPair(
            neural=ForecastRecord('neural', 'unavailable', 'insufficient_history'),
            baseline=ForecastRecord('baseline', 'available', values=values),
        )


def test_clock_completes_the_run_when_playback_reaches_t_finish(tmp_path) -> None:
    playback.clear_cache()
    conn = connect(tmp_path / 'completion.sqlite3')
    try:
        ids = PlanService(conn, StubProvider()).create_plan(5, 'baseline')
        RunService(conn, seed_source=lambda: 7).start(ids['run_id'])
        host = ClockHost(conn)
        wall = [1000.0]

        def step() -> float:
            wall[0] += 60.0
            return wall[0]

        host.clock.time_source = step
        host.clock.interval = 0
        woken: list[dict] = []
        host.clock.subscribe(woken.append)

        async def play() -> None:
            host.clock.start(ids['run_id'])
            host.clock.set_speed(DEMO_SPEED)
            task = host.clock._task
            assert task is not None
            await asyncio.wait_for(task, timeout=60)

        asyncio.run(play())
        run = RunRepo(conn).get(ids['run_id'])
        tl = playback.load_timeline(conn, ids['run_id'])
        assert run['state'] == 'completed'
        assert run['clock_ticks'] == tl.t_finish
        assert run['event_cursor'] == len(tl.events)
        assert SummaryRepo(conn).get(ids['run_id'])['t_finish_ticks'] == tl.t_finish
        assert AnalysisRepo(conn).get_staffing_analysis(ids['run_id']) is not None
        assert woken[-1] == {'run_id': ids['run_id'], 'state': 'completed'}
        assert host.clock._task is None
    finally:
        conn.close()
