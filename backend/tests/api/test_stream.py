"""Focused SSE tests for task 15.4 (Requirements 27.1-27.4, 11.17). Full suite is task 15.8.

Every stream here is finite: ``stream_max_messages`` ends it after N messages, or the run
is terminal/planned so the server closes it.
"""

from __future__ import annotations

import json
import threading

import pytest
from fastapi.testclient import TestClient

from ghostshift.api.main import create_app
from ghostshift.api.routers.stream import parse_last_event_id
from ghostshift.persistence.db import connect

from .test_plans_config_history import StubProvider, create
from .test_runs import post
from .test_snapshot_events import assert_public_shape, paused_at


@pytest.fixture()
def db_path(tmp_path):
    return tmp_path / "stream.sqlite3"


@pytest.fixture()
def client(db_path):
    app = create_app(db_path, StubProvider())
    app.state.stream_poll_seconds = 0.05
    with TestClient(app) as c:
        yield c


def _parse_block(block: str):
    fields = dict(line.split(": ", 1) for line in block.split("\n"))
    return fields["id"], fields["event"], json.loads(fields["data"])


def _run_row_text(client, run_id) -> str:
    try:
        conn = connect(client.app.state.db_path)
        try:
            row = conn.execute(
                "SELECT state, sample_id, event_cursor FROM run WHERE id=?", (run_id,)
            ).fetchone()
        finally:
            conn.close()
        return "missing" if row is None else f"state={row[0]} sample_id={row[1]} event_cursor={row[2]}"
    except Exception as exc:  # diagnostics must not mask the real failure
        return f"unreadable ({exc!r})"


def read_stream(
    client,
    run_id,
    max_messages,
    last_event_id=None,
    timeout_s=10.0,
    advance=None,
    advance_after=1,
):
    """Read a finite SSE stream; returns ``[(id, event, data), ...]``. Always time-bounded.

    The read runs in a worker thread and is consumed line by line. The main thread waits at
    most ``timeout_s``. Server-side test hooks end the stream even if nothing arrives:
    ``stream_max_messages`` (count), ``stream_idle_limit_seconds`` (no new commit for
    timeout_s/2, sets ``stream_idle_ended``).

    ``advance`` (optional callable) is run on its own thread only after the server has sent
    ``advance_after`` messages (``stream_on_message`` hook sets a ``threading.Event``), so the
    stream is known to be subscribed and past its initial messages before the commit happens.
    """
    state = client.app.state
    state.stream_max_messages = max_messages
    state.stream_idle_limit_seconds = timeout_s / 2
    state.stream_idle_ended = False
    ready = threading.Event()
    state.stream_on_message = lambda count, _msg: ready.set() if count >= advance_after else None
    headers = {"Last-Event-ID": last_event_id} if last_event_id is not None else {}
    messages: list = []
    outcome: dict = {}

    def reader() -> None:
        try:
            with client.stream("GET", f"/api/runs/{run_id}/stream", headers=headers) as resp:
                outcome["status"] = resp.status_code
                outcome["ctype"] = resp.headers.get("content-type", "")
                buf: list[str] = []
                for line in resp.iter_lines():
                    if line == "":
                        if buf:
                            messages.append(_parse_block("\n".join(buf)))
                            buf = []
                    else:
                        buf.append(line)
                if buf:
                    messages.append(_parse_block("\n".join(buf)))
        except BaseException as exc:  # reported by the main thread
            outcome["error"] = exc

    advancer = None
    if advance is not None:

        def run_advance() -> None:
            if not ready.wait(timeout_s):
                outcome["advance_error"] = AssertionError(
                    f"stream never sent {advance_after} messages within {timeout_s}s; advance not run"
                )
                return
            try:
                advance()
            except BaseException as exc:
                outcome["advance_error"] = exc

        advancer = threading.Thread(target=run_advance, daemon=True)
        advancer.start()
    worker = threading.Thread(target=reader, daemon=True)
    worker.start()
    worker.join(timeout_s)

    def fail(reason: str) -> None:
        got = list(messages)
        pytest.fail(
            f"{reason}: run_id={run_id} last_event_id_sent={last_event_id!r} "
            f"expected={max_messages} received={len(got)} "
            f"kinds={[k for _, k, _ in got]} ids={[i for i, _, _ in got]} "
            f"run_row[{_run_row_text(client, run_id)}]",
            pytrace=False,
        )

    if worker.is_alive():
        state.stream_max_messages = 0  # let a stuck server generator stop at its next step
        fail(f"SSE read timed out after {timeout_s}s")
    if advancer is not None:
        advancer.join(timeout_s)
        if advancer.is_alive():
            fail("advance thread did not finish")
        if "advance_error" in outcome:
            raise outcome["advance_error"]
    if "error" in outcome:
        raise outcome["error"]
    assert outcome["status"] == 200
    assert outcome["ctype"].startswith("text/event-stream")
    if state.stream_idle_ended and len(messages) < max_messages:
        fail("SSE stream went idle before the expected messages arrived")
    return messages


def test_parse_last_event_id() -> None:
    assert parse_last_event_id("3:42") == (3, 42)
    for bad in (None, "", "abc", "3", "3:", "3:x", "-1:4", "3:4:5"):
        assert parse_last_event_id(bad) is None


def test_first_message_is_snapshot_without_last_event_id(client, db_path) -> None:
    run_id, tick, cursor = paused_at(client, db_path)
    (msg_id, kind, data), = read_stream(client, run_id, 1)
    assert kind == "snapshot"
    assert data == client.get(f"/api/runs/{run_id}/snapshot").json()
    assert_public_shape(data)
    assert msg_id == f"{data['epoch']}:{cursor}"


def test_malformed_last_event_id_sends_snapshot(client, db_path) -> None:
    run_id, _, _ = paused_at(client, db_path)
    (_, kind, _), = read_stream(client, run_id, 1, "garbage")
    assert kind == "snapshot"


def test_resume_same_epoch_sends_only_missing_events_then_continues(client, db_path) -> None:
    run_id, _, cursor = paused_at(client, db_path)
    epoch = client.get(f"/api/runs/{run_id}/snapshot").json()["epoch"]
    full = {e["seq"]: e for e in client.get(f"/api/runs/{run_id}/events").json()["events"]}

    def advance() -> None:
        conn = connect(db_path)
        try:
            tick = conn.execute(
                "SELECT time_ticks FROM run_event WHERE run_id=? AND seq=?", (run_id, cursor + 3)
            ).fetchone()[0]
            conn.execute(
                "UPDATE run SET clock_ticks=?, event_cursor=?, sample_id=COALESCE(sample_id,0)+1 WHERE id=?",
                (tick, cursor + 3, run_id),
            )
            conn.commit()
        finally:
            conn.close()

    # Two replayed events are sent first; the raw commit then runs after message 2. It is
    # not made through the clock, so the stream sees it via the stream_poll_seconds poll.
    messages = read_stream(client, run_id, 5, f"{epoch}:{cursor - 2}", advance=advance, advance_after=2)
    assert [k for _, k, _ in messages] == ["event"] * 5
    assert [d["seq"] for _, _, d in messages] == list(range(cursor - 1, cursor + 4))
    assert [i for i, _, _ in messages] == [f"{epoch}:{s}" for s in range(cursor - 1, cursor + 4)]
    for _, _, d in messages[:2]:
        assert d == full[d["seq"]]


def test_live_sample_message_shape(client, db_path) -> None:
    run_id, _, cursor = paused_at(client, db_path)
    epoch = client.get(f"/api/runs/{run_id}/snapshot").json()["epoch"]

    def advance() -> None:
        conn = connect(db_path)
        try:
            tick = conn.execute(
                "SELECT time_ticks FROM run_event WHERE run_id=? AND seq=?", (run_id, cursor + 1)
            ).fetchone()[0]
            conn.execute(
                "UPDATE run SET clock_ticks=?, event_cursor=?, sample_id=COALESCE(sample_id,0)+1 WHERE id=?",
                (tick, cursor + 1, run_id),
            )
            conn.commit()
        finally:
            conn.close()

    # The raw commit runs after the snapshot message was sent; it bypasses the clock, so the
    # stream picks it up through the stream_poll_seconds poll.
    messages = read_stream(client, run_id, 3, advance=advance, advance_after=1)
    assert [k for _, k, _ in messages] == ["snapshot", "event", "sample"]
    sample = messages[2][2]
    assert set(sample) == {"epoch", "sample_id", "clock_ticks", "event_cursor", "state", "speed"}
    assert sample["event_cursor"] == cursor + 1 and sample["epoch"] == epoch
    assert messages[2][0] == f"{epoch}:{cursor + 1}"


def test_reset_on_epoch_mismatch(client, db_path) -> None:
    run_id, _, cursor = paused_at(client, db_path)
    epoch = client.get(f"/api/runs/{run_id}/snapshot").json()["epoch"]
    (msg_id, kind, data), = read_stream(client, run_id, 1, f"{epoch + 1}:{cursor - 1}")
    assert kind == "reset"
    assert data == client.get(f"/api/runs/{run_id}/snapshot").json()
    assert msg_id == f"{epoch}:{cursor}"


def test_reset_when_cursor_ahead_of_server(client, db_path) -> None:
    run_id, _, cursor = paused_at(client, db_path)
    epoch = client.get(f"/api/runs/{run_id}/snapshot").json()["epoch"]
    (_, kind, data), = read_stream(client, run_id, 1, f"{epoch}:{cursor + 1}")
    assert kind == "reset"
    assert data["event_cursor"] == cursor


def test_planned_run_streams_null_snapshot_and_closes(client) -> None:
    run_id = create(client)["run_id"]
    (_, kind, data), = read_stream(client, run_id, 10)
    assert kind == "snapshot" and data is None


def test_terminal_run_streams_snapshot_and_closes(client, db_path) -> None:
    run_id, _, _ = paused_at(client, db_path)
    assert post(client, run_id, "cancel").status_code == 200
    messages = read_stream(client, run_id, 10)
    assert [k for _, k, _ in messages] == ["snapshot"]
    assert messages[0][2]["state"] == "cancelled"


def test_unknown_run_is_404(client) -> None:
    assert client.get("/api/runs/nope/stream").status_code == 404
