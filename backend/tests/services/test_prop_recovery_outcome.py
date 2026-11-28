"""Property 25 tests (task 12.13).

Feature: ghostshift-production-intelligence, Property 25: Pause, cancel, and crash recovery preserve outcome

Validates: Requirements 11.6, 11.7, 11.8, 11.10, 11.11, 11.12, 20.12, 20.22, 20.23
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from ghostshift.persistence.db import connect
from ghostshift.services import playback
from ghostshift.services.plans import OUTCOMES, ForecastPair, ForecastRecord, ForecastValue, PlanService
from ghostshift.services.recovery import recover_on_startup
from ghostshift.services.runs import RunService

T_LINE = 240_000
SKIP = {"run_id", "created_at"}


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


def new_run(conn, seed):
    run_id = PlanService(conn, StubProvider()).create_plan(5, "baseline")["run_id"]
    svc = RunService(conn, seed_source=lambda: seed)
    svc.start(run_id)
    return svc, run_id


def row(conn, run_id):
    return conn.execute("SELECT * FROM run WHERE id=?", (run_id,)).fetchone()


def realization(conn, run_id):
    r = row(conn, run_id)
    return (r["root_seed"], r["realization_hash"], r["rng_details_json"])


def rows_of(conn, table, run_id):
    cur = conn.execute(f"SELECT * FROM {table} WHERE run_id=? ORDER BY rowid", (run_id,))
    return [tuple(r) for r in cur.fetchall()]


def timeline_rows(conn, run_id):
    return tuple(rows_of(conn, t, run_id) for t in ("package", "interruption", "run_event"))


def summary_of(conn, run_id):
    r = conn.execute("SELECT * FROM run_summary WHERE run_id=?", (run_id,)).fetchone()
    return None if r is None else {k: r[k] for k in r.keys() if k not in SKIP}


@settings(max_examples=15, deadline=None, database=None)
@given(
    seed=st.integers(min_value=0, max_value=(1 << 128) - 1),
    ops=st.lists(st.sampled_from(["pause", "resume", "crash"]), min_size=0, max_size=4),
    positions=st.lists(st.integers(min_value=0, max_value=T_LINE), min_size=4, max_size=4).map(sorted),
    final=st.sampled_from(["finish", "cancel"]),
)
def test_pause_cancel_recovery_preserve_outcome(seed, ops, positions, final) -> None:
    playback.clear_cache()
    with tempfile.TemporaryDirectory() as tmp:
        conn = connect(Path(tmp) / "interrupted.sqlite3")
        ref = connect(Path(tmp) / "straight.sqlite3")
        try:
            svc, run_id = new_run(conn, seed)
            real0 = realization(conn, run_id)
            rows0 = timeline_rows(conn, run_id)
            r0 = row(conn, run_id)
            clock, cursor = r0["clock_ticks"], r0["event_cursor"]
            pending = list(positions)

            for op in ops:
                state = row(conn, run_id)["state"]
                if op == "pause" and state == "running":
                    pos = pending.pop(0)
                    clock, cursor = pos, pos // 100
                    svc.pause(run_id, clock_ticks=clock, event_cursor=cursor)
                elif op == "resume" and state == "paused":
                    svc.resume(run_id)
                elif op == "crash":
                    if state == "paused":
                        svc.resume(run_id)
                    before = row(conn, run_id)
                    assert before["state"] == "running"
                    assert recover_on_startup(conn) == [(run_id, "paused")]
                    after = row(conn, run_id)
                    assert after["state"] == "paused"
                    assert after["clock_ticks"] == before["clock_ticks"] == clock
                    assert after["event_cursor"] == before["event_cursor"] == cursor
                    assert after["recovery_epoch"] == before["recovery_epoch"] + 1
                assert realization(conn, run_id) == real0
                assert timeline_rows(conn, run_id) == rows0
                assert not conn.in_transaction

            if final == "finish":
                if row(conn, run_id)["state"] == "paused":
                    svc.resume(run_id)
                svc.finish(run_id)
                assert row(conn, run_id)["state"] == "completed"
                ref_svc, ref_id = new_run(ref, seed)
                ref_svc.finish(ref_id)
                assert summary_of(conn, run_id) == summary_of(ref, ref_id)
            else:
                svc.cancel(run_id)
                done = row(conn, run_id)
                assert done["state"] == "cancelled"
                assert done["clock_ticks"] == clock
                assert done["event_cursor"] == cursor
                assert summary_of(conn, run_id) is None

            assert realization(conn, run_id) == real0
            assert timeline_rows(conn, run_id) == rows0
            assert not conn.in_transaction
        finally:
            conn.close()
            ref.close()
            playback.clear_cache()


def test_inconsistent_run_fails_without_touching_other_rows() -> None:
    playback.clear_cache()
    with tempfile.TemporaryDirectory() as tmp:
        conn = connect(Path(tmp) / "inconsistent.sqlite3")
        try:
            svc, run_id = new_run(conn, 123456789012345678901234567890)
            svc.pause(run_id, clock_ticks=50_000, event_cursor=500)
            svc.resume(run_id)
            conn.execute("PRAGMA foreign_keys = OFF")
            conn.execute("DROP TRIGGER package_no_delete")
            conn.execute("DELETE FROM package WHERE run_id=? AND package_id=5000", (run_id,))
            real0 = realization(conn, run_id)
            rows0 = timeline_rows(conn, run_id)

            assert recover_on_startup(conn) == [(run_id, "failed")]
            after = row(conn, run_id)
            assert after["state"] == "failed"
            assert after["failure_reason"]
            assert "package" in after["failure_reason"]
            assert after["clock_ticks"] == 50_000
            assert realization(conn, run_id) == real0
            assert timeline_rows(conn, run_id) == rows0
            assert summary_of(conn, run_id) is None
            assert not conn.in_transaction
        finally:
            conn.close()
            playback.clear_cache()
