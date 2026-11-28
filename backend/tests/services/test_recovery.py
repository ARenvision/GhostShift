"""Crash recovery tests (task 12.7). Requirements 11.10, 11.11, 11.12, 19.15.

Inconsistent states are created by dropping the immutability triggers of the tmp
database (and turning foreign keys off) and then deleting or altering rows directly.
That reproduces what a torn write would leave behind without touching production code.
"""

from __future__ import annotations

import pytest

from ghostshift.persistence.db import connect
from ghostshift.services import playback
from ghostshift.services.plans import OUTCOMES, ForecastPair, ForecastRecord, ForecastValue, PlanService
from ghostshift.services.recovery import recover_on_startup
from ghostshift.services.runs import RunService

SEED = 123456789012345678901234567890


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


def make_conn(tmp_path, name):
    return connect(tmp_path / name)


def new_run(conn, start=True):
    run_id = PlanService(conn, StubProvider()).create_plan(5, "baseline")["run_id"]
    svc = RunService(conn, seed_source=lambda: SEED)
    if start:
        svc.start(run_id)
    return svc, run_id


def row(conn, run_id):
    return conn.execute("SELECT * FROM run WHERE id=?", (run_id,)).fetchone()


@pytest.fixture()
def conn(tmp_path):
    c = make_conn(tmp_path, "recovery.sqlite3")
    playback.clear_cache()
    yield c
    c.close()


def crash_with_position(conn, svc, run_id):
    """Commit a mid-shift position, then leave the Run in `running` as a crash would."""
    svc.pause(run_id, clock_ticks=50_000, event_cursor=1234)
    svc.resume(run_id)
    assert row(conn, run_id)["state"] == "running"


def test_consistent_running_run_becomes_paused_with_epoch(conn) -> None:
    svc, run_id = new_run(conn)
    crash_with_position(conn, svc, run_id)
    before = row(conn, run_id)

    assert recover_on_startup(conn) == [(run_id, "paused")]
    after = row(conn, run_id)
    assert after["state"] == "paused"
    assert after["clock_ticks"] == before["clock_ticks"] == 50_000
    assert after["event_cursor"] == before["event_cursor"] == 1234
    assert after["recovery_epoch"] == before["recovery_epoch"] + 1
    assert after["failure_reason"] is None


def test_resume_and_finish_matches_uninterrupted_run(tmp_path) -> None:
    a = make_conn(tmp_path, "interrupted.sqlite3")
    b = make_conn(tmp_path, "straight.sqlite3")
    try:
        svc_a, id_a = new_run(a)
        crash_with_position(a, svc_a, id_a)
        recover_on_startup(a)
        svc_a.resume(id_a)
        assert row(a, id_a)["clock_ticks"] == 50_000
        done_a = svc_a.finish(id_a)

        svc_b, id_b = new_run(b)
        done_b = svc_b.finish(id_b)

        skip = {"run_id", "created_at"}
        keys = [k for k in done_a.keys() if k not in skip]
        assert {k: done_a[k] for k in keys} == {k: done_b[k] for k in keys}
    finally:
        a.close()
        b.close()


def test_missing_package_row_fails_run(conn) -> None:
    svc, run_id = new_run(conn)
    conn.execute("PRAGMA foreign_keys = OFF")
    conn.execute("DROP TRIGGER package_no_delete")
    conn.execute("DELETE FROM package WHERE run_id=? AND package_id=5000", (run_id,))

    assert recover_on_startup(conn) == [(run_id, "failed")]
    after = row(conn, run_id)
    assert after["state"] == "failed"
    assert "package" in after["failure_reason"]


def test_tampered_realization_fails_run(conn) -> None:
    _, run_id = new_run(conn)
    conn.execute("DROP TRIGGER package_no_update")
    conn.execute(
        "UPDATE package SET category = category % 8 + 1 WHERE run_id=? AND package_id ="
        " (SELECT MIN(package_id) FROM package WHERE run_id=? AND category IS NOT NULL)",
        (run_id, run_id),
    )

    assert recover_on_startup(conn) == [(run_id, "failed")]
    after = row(conn, run_id)
    assert after["state"] == "failed"
    assert after["failure_reason"]


def test_missing_event_row_fails_run(conn) -> None:
    _, run_id = new_run(conn)
    conn.execute("DROP TRIGGER run_event_no_delete")
    conn.execute(
        "DELETE FROM run_event WHERE run_id=? AND seq=(SELECT MAX(seq) FROM run_event WHERE run_id=?)",
        (run_id, run_id),
    )

    assert recover_on_startup(conn) == [(run_id, "failed")]
    assert "event" in row(conn, run_id)["failure_reason"]


def test_non_running_runs_are_untouched(tmp_path) -> None:
    for name, target in (("planned", None), ("paused", "paused"), ("completed", "completed")):
        c = make_conn(tmp_path, f"{name}.sqlite3")
        try:
            svc, run_id = new_run(c, start=target is not None)
            if target == "paused":
                svc.pause(run_id, clock_ticks=10, event_cursor=1)
            elif target == "completed":
                svc.finish(run_id)
            before = dict(row(c, run_id))
            assert recover_on_startup(c) == []
            assert dict(row(c, run_id)) == before
        finally:
            c.close()


def test_recovery_is_idempotent(conn) -> None:
    svc, run_id = new_run(conn)
    crash_with_position(conn, svc, run_id)
    assert recover_on_startup(conn) == [(run_id, "paused")]
    after_first = dict(row(conn, run_id))
    assert recover_on_startup(conn) == []
    assert dict(row(conn, run_id)) == after_first
