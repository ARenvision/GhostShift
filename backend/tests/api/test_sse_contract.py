"""SSE contract tests for task 15.8 (Requirements 27.1, 27.2, 27.3, 27.6, 20.15).

Fills gaps left by test_stream.py (task 15.4): retained-window reset and boundary, recovery
epoch reset, publish-after-commit at the service level and through the stream, message ids
and public snapshot shape. Every stream is finite and time-bounded via ``read_stream``.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from ghostshift.api.main import create_app
from ghostshift.api.routers.stream import RETAINED_WINDOW
from ghostshift.persistence.db import connect
from ghostshift.persistence.repositories import RunRepo
from ghostshift.services import playback
from ghostshift.services.clock import RunClock
from ghostshift.services.plans import PlanService
from ghostshift.services.runs import RunService

from .test_plans_config_history import StubProvider
from .test_snapshot_events import assert_public_shape, paused_at
from .test_stream import read_stream

SEED = 424242424242424242


class FakeTime:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture()
def db_path(tmp_path):
    return tmp_path / "sse_contract.sqlite3"


@pytest.fixture()
def client(db_path):
    app = create_app(db_path, StubProvider())
    app.state.stream_poll_seconds = 0.05
    with TestClient(app) as c:
        yield c


def snapshot_of(client, run_id):
    return client.get(f"/api/runs/{run_id}/snapshot").json()


# --- retained window -------------------------------------------------------------------


def test_reset_when_cursor_older_than_retained_window(client, db_path) -> None:
    assert RETAINED_WINDOW == 400
    run_id, _, cursor = paused_at(client, db_path, event_index=600)
    assert cursor > RETAINED_WINDOW + 1
    snap = snapshot_of(client, run_id)
    epoch = snap["epoch"]
    (msg_id, kind, data), = read_stream(client, run_id, 1, f"{epoch}:{cursor - RETAINED_WINDOW - 1}")
    assert kind == "reset"
    assert data == snap
    assert_public_shape(data)
    assert msg_id == f"{epoch}:{cursor}"


def test_resume_at_exact_window_boundary_sends_events(client, db_path) -> None:
    run_id, _, cursor = paused_at(client, db_path, event_index=600)
    epoch = snapshot_of(client, run_id)["epoch"]
    messages = read_stream(client, run_id, 3, f"{epoch}:{cursor - RETAINED_WINDOW}")
    assert [k for _, k, _ in messages] == ["event"] * 3
    first = cursor - RETAINED_WINDOW + 1
    assert [d["seq"] for _, _, d in messages] == [first, first + 1, first + 2]
    assert [i for i, _, _ in messages] == [f"{epoch}:{s}" for s in (first, first + 1, first + 2)]


# --- recovery epoch --------------------------------------------------------------------


def test_recovery_epoch_bump_resets_old_epoch_client(client, db_path) -> None:
    run_id, _, cursor = paused_at(client, db_path)
    old_epoch = snapshot_of(client, run_id)["epoch"]
    conn = connect(db_path)
    try:
        conn.execute("UPDATE run SET recovery_epoch=recovery_epoch+1 WHERE id=?", (run_id,))
        conn.commit()
    finally:
        conn.close()
    snap = snapshot_of(client, run_id)
    assert snap["epoch"] == old_epoch + 1
    (msg_id, kind, data), = read_stream(client, run_id, 1, f"{old_epoch}:{cursor}")
    assert kind == "reset"
    assert data["epoch"] == old_epoch + 1
    assert data["counters"] == snap["counters"]
    assert data == snap
    assert_public_shape(data)
    assert msg_id == f"{old_epoch + 1}:{cursor}"


# --- ids and shapes --------------------------------------------------------------------


def test_snapshot_and_reset_use_public_shape_and_epoch_cursor_ids(client, db_path) -> None:
    run_id, _, cursor = paused_at(client, db_path)
    epoch = snapshot_of(client, run_id)["epoch"]
    (i1, k1, d1), = read_stream(client, run_id, 1)
    (i2, k2, d2), = read_stream(client, run_id, 1, f"{epoch}:{cursor + 5}")
    assert (k1, k2) == ("snapshot", "reset")
    for msg_id, data in ((i1, d1), (i2, d2)):
        assert_public_shape(data)
        assert msg_id == f"{data['epoch']}:{data['event_cursor']}"


# --- publish after commit --------------------------------------------------------------


def started_clock(path):
    playback.clear_cache()
    conn = connect(path)
    ids = PlanService(conn, StubProvider()).create_plan(5, "baseline")
    RunService(conn, seed_source=lambda: SEED).start(ids["run_id"])
    ft = FakeTime()
    clock = RunClock(conn, time_source=ft)
    clock.start(ids["run_id"], run_task=False)
    return conn, ids["run_id"], clock, ft


def test_subscriber_sees_committed_row_before_publish(tmp_path) -> None:
    path = tmp_path / "pub.sqlite3"
    conn, run_id, clock, ft = started_clock(path)
    other = connect(path)
    seen = []

    def on_sample(sample):
        row = other.execute("SELECT * FROM run WHERE id=?", (run_id,)).fetchone()
        seen.append(
            (
                (sample["sample_id"], sample["event_cursor"], sample["clock_ticks"]),
                (row["sample_id"], row["event_cursor"], row["clock_ticks"]),
            )
        )

    clock.subscribe(on_sample)
    try:
        for _ in range(3):
            ft.now += 30
            clock.tick_once(ft.now)
    finally:
        other.close()
        conn.close()
    assert len(seen) == 3
    for published, stored in seen:
        assert published == stored
    assert [p[0] for p, _ in seen] == [1, 2, 3]


def test_clock_write_failure_never_publishes(tmp_path, monkeypatch) -> None:
    """``RunRepo.update_clock`` raises inside the sample write, before COMMIT, so the
    transaction rolls back: no subscriber call and the run row is unchanged.

    This is not an actual COMMIT failure. Faults on the COMMIT statement itself are swept by
    ``test_every_fault_point_is_all_or_nothing`` in backend/tests/services/
    test_prop_ordering_commit.py (Property 16); basic rollback is in
    ``test_unit_of_work_rolls_back`` in backend/tests/persistence/test_repositories_basic.py.
    """
    path = tmp_path / "fail.sqlite3"
    conn, run_id, clock, ft = started_clock(path)
    calls = []
    clock.subscribe(calls.append)

    def boom(self, *args, **kwargs):
        raise RuntimeError("clock write failed")

    monkeypatch.setattr(RunRepo, "update_clock", boom)
    before = dict(conn.execute("SELECT * FROM run WHERE id=?", (run_id,)).fetchone())
    ft.now += 30
    with pytest.raises(RuntimeError):
        clock.tick_once(ft.now)
    after = dict(conn.execute("SELECT * FROM run WHERE id=?", (run_id,)).fetchone())
    conn.close()
    assert calls == []
    assert after == before


def test_clock_write_failure_emits_no_sse_message_for_that_sample(client, db_path, monkeypatch) -> None:
    """``RunRepo.update_clock`` raises once inside the sample write, before COMMIT, so that
    sample's transaction rolls back and the stream emits nothing for it; the next sample
    commits and is the only one published.

    This is not an actual COMMIT failure; see ``test_every_fault_point_is_all_or_nothing`` in
    backend/tests/services/test_prop_ordering_commit.py for faults on COMMIT itself.
    """
    run_id, tick, cursor = paused_at(client, db_path)
    epoch = snapshot_of(client, run_id)["epoch"]
    conn = connect(db_path)
    try:
        conn.execute("UPDATE run SET state='running' WHERE id=?", (run_id,))
        conn.commit()
        sample_before = conn.execute("SELECT sample_id FROM run WHERE id=?", (run_id,)).fetchone()[0]
    finally:
        conn.close()

    lost_seconds, kept_seconds = 100, 60
    kept_tick = tick + kept_seconds * 10
    conn = connect(db_path)
    try:
        new_cursor = conn.execute(
            "SELECT MAX(seq) FROM run_event WHERE run_id=? AND time_ticks<=?", (run_id, kept_tick)
        ).fetchone()[0]
    finally:
        conn.close()
    n_events = new_cursor - cursor

    original = RunRepo.update_clock
    state = {"failed": False}

    def fail_once(self, *args, **kwargs):
        if not state["failed"]:
            state["failed"] = True
            raise RuntimeError("clock write failed")
        return original(self, *args, **kwargs)

    monkeypatch.setattr(RunRepo, "update_clock", fail_once)
    published = []

    def advance() -> None:
        playback.clear_cache()
        c = connect(db_path)
        try:
            ft = FakeTime()
            clock = RunClock(c, time_source=ft)
            clock.start(run_id, run_task=False)
            clock.subscribe(published.append)
            ft.now += lost_seconds
            try:
                clock.tick_once(ft.now)
            except RuntimeError:
                pass
            ft.now += kept_seconds
            clock.tick_once(ft.now)
        finally:
            c.close()

    # No replayed events exist (resume cursor == committed cursor), so advance_after=0: it runs
    # once the stream has subscribed and captured its initial position. The commit is made by
    # a separate RunClock, not the app's clock host, so the stream sees it via the poll.
    messages = read_stream(client, run_id, n_events + 1, f"{epoch}:{cursor}", advance=advance, advance_after=0)

    assert state["failed"]
    assert len(published) == 1  # only the committed sample was published
    samples = [d for _, k, d in messages if k == "sample"]
    assert len(samples) == 1
    assert samples[0]["clock_ticks"] == kept_tick
    assert samples[0]["sample_id"] == sample_before + 1
    assert samples[0]["event_cursor"] == new_cursor
    for msg_id, kind, data in messages:
        assert kind in ("event", "sample")
        seq = data["seq"] if kind == "event" else data["event_cursor"]
        assert msg_id == f"{epoch}:{seq}"
        assert seq <= new_cursor
