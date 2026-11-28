"""RunClock and playback tests (task 12.5).

Requirements 10.8, 11.16, 11.17, 17.5, 17.9, 17.11, 25.9, 27.1.
"""

from __future__ import annotations

import pytest

from ghostshift.engine.snapshot import snapshot as engine_snapshot
from ghostshift.engine.units import TICKS_PER_SECOND
from ghostshift.persistence.db import connect
from ghostshift.services import playback
from ghostshift.services.clock import RunClock
from ghostshift.services.plans import (
    OUTCOMES,
    ForecastPair,
    ForecastRecord,
    ForecastValue,
    PlanService,
)
from ghostshift.services.runs import RunService

SEED = 424242424242424242
PACKAGES = 5000


class StubProvider:
    def forecast(self, history, window_length, spec):
        values = tuple(
            ForecastValue(o, 1.0, 2.0, "count" if o == "defect_count" else "minutes")
            for o in OUTCOMES
        )
        return ForecastPair(
            neural=ForecastRecord("neural", "unavailable", "insufficient_history"),
            baseline=ForecastRecord("baseline", "available", values=values),
        )


class FakeTime:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def started_run(path):
    conn = connect(path)
    ids = PlanService(conn, StubProvider()).create_plan(5, "baseline")
    RunService(conn, seed_source=lambda: SEED).start(ids["run_id"])
    return conn, ids["run_id"]


@pytest.fixture()
def env(tmp_path):
    playback.clear_cache()
    path = tmp_path / "clock.sqlite3"
    conn, run_id = started_run(path)
    ft = FakeTime()
    clock = RunClock(conn, time_source=ft)
    clock.start(run_id, run_task=False)
    yield conn, run_id, clock, ft, path
    conn.close()


def run_row(conn, run_id):
    return conn.execute("SELECT * FROM run WHERE id=?", (run_id,)).fetchone()


def test_tick_once_advances_commits_and_cursor_matches(env) -> None:
    conn, run_id, clock, ft, _ = env
    tl = playback.load_timeline(conn, run_id)
    for speed in (1, 4):
        ft.now += 3
        before = run_row(conn, run_id)
        sample = clock.tick_once(ft.now)
        row = run_row(conn, run_id)
        assert row["clock_ticks"] == before["clock_ticks"] + 3 * TICKS_PER_SECOND * speed
        assert row["sample_id"] == before["sample_id"] + 1 == sample["sample_id"]
        assert row["event_cursor"] == playback.cursor_for_tick(tl, row["clock_ticks"])
        clock.set_speed(speed * 4, ft.now)


def test_subscriber_notified_after_commit_from_other_connection(env) -> None:
    _, run_id, clock, ft, path = env
    other = connect(path)
    seen = []

    def on_sample(sample):
        row = other.execute("SELECT * FROM run WHERE id=?", (run_id,)).fetchone()
        seen.append((sample, row["clock_ticks"], row["event_cursor"], row["sample_id"]))

    clock.subscribe(on_sample)
    ft.now += 50
    clock.tick_once(ft.now)
    other.close()
    assert len(seen) == 1
    sample, ticks, cursor, sid = seen[0]
    assert (ticks, cursor, sid) == (
        sample["clock_ticks"], sample["event_cursor"], sample["sample_id"],
    )
    assert ticks == 50 * TICKS_PER_SECOND


def test_clock_caps_at_t_finish(env) -> None:
    conn, run_id, clock, ft, _ = env
    tl = playback.load_timeline(conn, run_id)
    clock.set_speed(16, ft.now)
    ft.now += 1_000_000
    clock.tick_once(ft.now)
    row = run_row(conn, run_id)
    assert row["clock_ticks"] == tl.t_finish
    assert row["event_cursor"] == len(tl.events)


def test_speed_changes_only_rate(env, tmp_path) -> None:
    conn, run_id, clock, ft, _ = env
    ft.now += 100
    clock.set_speed(16, ft.now)
    ft.now += 10
    clock.tick_once(ft.now)
    fast = run_row(conn, run_id)
    snap_fast = playback.build_snapshot(conn, run_id)

    conn2, run2 = started_run(tmp_path / "slow.sqlite3")
    ft2 = FakeTime()
    slow = RunClock(conn2, time_source=ft2)
    slow.start(run2, run_task=False)
    ft2.now += 100 + 160
    slow.tick_once(ft2.now)
    slow_row = run_row(conn2, run2)
    snap_slow = playback.build_snapshot(conn2, run2)
    conn2.close()

    assert fast["realization_hash"] == slow_row["realization_hash"]
    assert fast["clock_ticks"] == slow_row["clock_ticks"] == 260 * TICKS_PER_SECOND
    assert snap_fast["counters"] == snap_slow["counters"]
    assert snap_fast["events"] == snap_slow["events"]


def test_invalid_speed_rejected(env) -> None:
    with pytest.raises(ValueError):
        env[2].set_speed(3)


def test_events_after_never_beyond_cursor(env) -> None:
    conn, run_id, clock, ft, _ = env
    assert playback.events_after(conn, run_id, 0) == []
    ft.now += 200
    clock.tick_once(ft.now)
    cursor = run_row(conn, run_id)["event_cursor"]
    total = conn.execute("SELECT COUNT(*) FROM run_event WHERE run_id=?", (run_id,)).fetchone()[0]
    assert cursor < total
    got = playback.events_after(conn, run_id, 0)
    assert [e["seq"] for e in got] == list(range(1, cursor + 1))
    half = cursor // 2
    assert [e["seq"] for e in playback.events_after(conn, run_id, half)] == list(
        range(half + 1, cursor + 1)
    )
    assert playback.events_after(conn, run_id, cursor) == []


def test_snapshot_counters_match_engine_and_sum(env) -> None:
    conn, run_id, clock, ft, _ = env
    ft.now += 1234
    clock.tick_once(ft.now)
    row = run_row(conn, run_id)
    snap = playback.build_snapshot(conn, run_id)
    tl = playback.load_timeline(conn, run_id)
    expected = engine_snapshot(tl, row["clock_ticks"])
    c = snap["counters"]
    assert (c["awaiting"], c["accepted"], c["queued"], c["in_service"]) == expected.state_counts
    assert c["awaiting"] + c["accepted"] + c["queued"] + c["in_service"] == PACKAGES
    assert snap["sample_id"] == row["sample_id"]
    assert snap["epoch"] == row["recovery_epoch"]
    assert snap["queue"]["package_ids"] == list(expected.queue)


def test_snapshot_carries_at_most_400_events(env) -> None:
    conn, run_id, clock, ft, _ = env
    ft.now += 5000
    clock.tick_once(ft.now)
    row = run_row(conn, run_id)
    snap = playback.build_snapshot(conn, run_id)
    assert row["event_cursor"] > playback.SNAPSHOT_EVENT_LIMIT
    assert len(snap["events"]) == playback.SNAPSHOT_EVENT_LIMIT
    assert snap["events"][-1]["seq"] == row["event_cursor"]
    assert all(e["seq"] <= row["event_cursor"] for e in snap["events"])
