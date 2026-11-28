# Feature: ghostshift-production-intelligence, Property 26: Reveal-only-elapsed events
"""Property 26 over the HTTP API (Requirements 11.16, 11.17, 17.11, 27.1, 27.4).

**Validates: Requirements 11.16, 11.17, 17.11, 27.1, 27.4**

The test sets up committed positions by writing ``clock_ticks``, ``event_cursor`` and
``sample_id`` directly on the run row, with the cursor the max seq whose ``time_ticks`` is
at or below the clock. It tests the endpoint reveal rule only. It does not test the
RunClock commit mechanism.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from hypothesis import HealthCheck, given, settings, strategies as st

from ghostshift.api.main import create_app
from ghostshift.persistence.db import connect

from .test_plans_config_history import StubProvider, assert_error, create
from .test_runs import post

FORBIDDEN = ("root_seed", "realization_hash", "t_finish", "T_finish")
SUMMARY_KEYS = ("t_finish", "plan_vs_actual", "overtime", "staffing", "summary")


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    db_path = tmp_path_factory.mktemp("reveal") / "reveal.sqlite3"
    with TestClient(create_app(db_path, StubProvider())) as client:
        run_id = create(client)["run_id"]
        assert post(client, run_id, "start").status_code == 200
        assert post(client, run_id, "pause").status_code == 200
        conn = connect(db_path)
        try:
            rows = conn.execute(
                "SELECT seq, time_ticks FROM run_event WHERE run_id=? ORDER BY seq", (run_id,)
            ).fetchall()
        finally:
            conn.close()
        events = [(r[0], r[1]) for r in rows]
        assert len(events) > 50
        yield client, db_path, run_id, events


def commit_position(db_path, run_id, events, index: int, sample_id: int) -> tuple[int, int]:
    tick = events[index][1]
    cursor = max(seq for seq, t in events if t <= tick)
    conn = connect(db_path)
    try:
        conn.execute(
            "UPDATE run SET clock_ticks=?, event_cursor=?, sample_id=? WHERE id=?",
            (tick, cursor, sample_id, run_id),
        )
        conn.commit()
    finally:
        conn.close()
    return tick, cursor


def fetch_all(client, run_id, after: int, limit: int) -> list[dict]:
    """Follow ``has_more`` pages from ``after``."""
    got: list[dict] = []
    while True:
        resp = client.get(f"/api/runs/{run_id}/events", params={"after": after, "limit": limit})
        assert resp.status_code == 200
        for word in FORBIDDEN:
            assert word not in resp.text
        body = resp.json()
        got.extend(body["events"])
        if not body["has_more"] or not body["events"]:
            return got
        after = body["events"][-1]["seq"]


pattern = st.one_of(
    # Resume close to the cursor, so even a page size of 1 stays cheap.
    st.tuples(st.integers(0, 300), st.sampled_from([1, 3, 7, 50, 500]), st.booleans()).map(
        lambda t: (("tail", t[0]), t[1], t[2])
    ),
    # Resume from anywhere, with full-size pages.
    st.tuples(st.floats(0, 1), st.just(500), st.booleans()).map(
        lambda t: (("frac", t[0]), t[1], t[2])
    ),
)


@settings(max_examples=25, deadline=None, database=None,
          suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(
    positions=st.lists(st.integers(0, 10**6), min_size=1, max_size=4),
    patterns=st.lists(pattern, min_size=1, max_size=4),
)
def test_reveal_only_elapsed_events(env, positions, patterns) -> None:
    client, db_path, run_id, events = env
    for step, raw in enumerate(positions):
        # Positions may go backwards, standing in for a recovery-style rollback.
        index = raw % len(events)
        sample_id = step + 1
        tick, cursor = commit_position(db_path, run_id, events, index, sample_id)
        prefix = [s for s, _ in events if s <= cursor]

        collected: dict[int, dict] = {}
        # A client that reads everything from the start sees exactly the prefix.
        for e in fetch_all(client, run_id, 0, 500):
            collected[e["seq"]] = e
        assert sorted(collected) == prefix

        for (mode, amount), limit, repeat in patterns:
            k = max(0, cursor - amount) if mode == "tail" else int(amount * cursor)
            have = {s for s in prefix if s <= k}
            got: list[dict] = []
            for _ in range(2 if repeat else 1):
                got = fetch_all(client, run_id, k, limit)
                assert all(e["seq"] > k and e["seq"] <= cursor for e in got)
                assert all(e["time_ticks"] <= tick for e in got)
                assert [e["seq"] for e in got] == [s for s in prefix if s > k]
            assert sorted(have | {e["seq"] for e in got}) == prefix

        snap_resp = client.get(f"/api/runs/{run_id}/snapshot")
        for word in FORBIDDEN:
            assert word not in snap_resp.text
        snap = snap_resp.json()
        assert snap["event_cursor"] == cursor and snap["clock_ticks"] == tick
        assert all(e["seq"] <= cursor and e["time_ticks"] <= tick for e in snap["recent_events"])

        for path in ("summary", "staffing"):
            resp = client.get(f"/api/runs/{run_id}/{path}")
            assert_error(resp, 409, "RUN_NOT_COMPLETED")
            for word in FORBIDDEN + tuple(k for k in SUMMARY_KEYS if k != "summary"):
                assert word not in resp.text
