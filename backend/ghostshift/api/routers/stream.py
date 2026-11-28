"""SSE stream for a Run (task 15.4; Requirements 27.1-27.4, 11.17; DDR-9, DDR-13).

Messages: ``snapshot``, ``reset`` (data = ``public_snapshot``), ``event`` (same dict as
``GET /events``) and ``sample`` (``{epoch, sample_id, clock_ticks, event_cursor, state,
speed}``). Every message has ``id: <epoch>:<event_cursor>``.

The clock wakes the stream only after a sample transaction has committed. The stream then
reads the committed run row and events, so nothing beyond the committed cursor is ever sent.
A periodic poll also catches commits made outside the clock (pause, immediate finish).

Test hooks on ``app.state`` (optional): ``stream_max_messages`` ends the stream after N
messages, ``stream_poll_seconds`` sets the idle poll interval, ``stream_idle_limit_seconds``
(default None) ends the stream after N seconds without a new committed position and sets
``stream_idle_ended``, and ``stream_on_message`` (default None) is called as
``hook(count, message_text)`` after each message was sent (and once as ``hook(0, "")`` when
the stream has subscribed and captured its initial position). All three are test-only.
"""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any, AsyncIterator

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from ghostshift.api.deps import db
from ghostshift.api.snapshot_view import committed_snapshot
from ghostshift.persistence.repositories import RunRepo
from ghostshift.services.playback import SNAPSHOT_EVENT_LIMIT, events_after
from ghostshift.services.runs import RunNotFound

router = APIRouter(prefix="/api/runs")

POLL_SECONDS = 5.0
# A resume older than the snapshot's recent-event window gets a reset instead of a long replay.
RETAINED_WINDOW = SNAPSHOT_EVENT_LIMIT
LIVE_STATES = ("running", "paused")
_ID = re.compile(r"^(\d+):(\d+)$")


def parse_last_event_id(value: str | None) -> tuple[int, int] | None:
    """(epoch, cursor) from ``Last-Event-ID``; None when absent or malformed."""
    if value is None:
        return None
    m = _ID.match(value.strip())
    return (int(m.group(1)), int(m.group(2))) if m else None


def _message(kind: str, epoch: int, cursor: int, data: Any) -> str:
    return f"id: {epoch}:{cursor}\nevent: {kind}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"


def _sample_data(run: Any) -> dict[str, Any]:
    return {
        "epoch": run["recovery_epoch"],
        "sample_id": run["sample_id"],
        "clock_ticks": run["clock_ticks"] or 0,
        "event_cursor": run["event_cursor"] or 0,
        "state": run["state"],
        "speed": run["playback_speed"],
    }


def _position(run: Any) -> tuple[Any, ...]:
    return (run["sample_id"], run["state"], run["playback_speed"], run["event_cursor"] or 0)


async def _stream(request: Request, run_id: str, last_id: tuple[int, int] | None) -> AsyncIterator[str]:
    """Wraps the message generator with the test-only ``stream_on_message`` hook.

    The hook runs after a message was handed to the transport (the generator resumes), as
    ``hook(count, message_text)``. Default None: no effect.
    """
    hook = getattr(request.app.state, "stream_on_message", None)
    inner = _stream_messages(request, run_id, last_id)
    count = 0
    try:
        async for msg in inner:
            yield msg
            count += 1
            if hook is not None:
                hook(count, msg)
    finally:
        await inner.aclose()  # type: ignore[attr-defined]


async def _stream_messages(request: Request, run_id: str, last_id: tuple[int, int] | None) -> AsyncIterator[str]:
    app = request.app
    limit: int | None = getattr(app.state, "stream_max_messages", None)
    poll: float = getattr(app.state, "stream_poll_seconds", POLL_SECONDS)
    idle_limit: float | None = getattr(app.state, "stream_idle_limit_seconds", None)
    loop = asyncio.get_running_loop()
    last_activity = loop.time()
    sent = 0

    def budget_left() -> bool:
        return limit is None or sent < limit

    wake = asyncio.Event()
    clock = app.state.clock_host.clock

    def on_sample(_sample: dict[str, Any]) -> None:
        wake.set()

    clock.subscribe(on_sample)  # subscribe before reading so no commit is missed
    try:
        with db(request) as conn:
            run = RunRepo(conn).get(run_id)
            if run is None:
                return
            epoch = run["recovery_epoch"]
            cursor = run["event_cursor"] or 0
            snap = committed_snapshot(conn, run_id, run)
            terminal = run["state"] not in LIVE_STATES
            resume = (
                last_id is not None
                and snap is not None
                and last_id[0] == epoch
                and last_id[1] <= cursor
                and cursor - last_id[1] <= RETAINED_WINDOW
            )
            pending: list[dict[str, Any]] = events_after(conn, run_id, last_id[1]) if resume else []  # type: ignore[index]
            seen = _position(run)

        ready_hook = getattr(app.state, "stream_on_message", None)
        if ready_hook is not None:
            ready_hook(0, "")  # test-only: subscribed and initial position captured

        if snap is None or terminal or not resume:
            # Planned and terminal runs always get a plain snapshot, then the stream closes.
            kind = "snapshot" if last_id is None or snap is None or terminal else "reset"
            yield _message(kind, epoch, cursor, snap)
            sent += 1
            if snap is None or terminal:
                return
            sent_cursor = cursor
        else:
            for ev in pending:
                if not budget_left():
                    return
                yield _message("event", epoch, ev["seq"], ev)
                sent += 1
            sent_cursor = cursor

        while budget_left():
            try:
                await asyncio.wait_for(wake.wait(), timeout=poll)
            except asyncio.TimeoutError:
                pass
            wake.clear()
            if await request.is_disconnected():
                return
            with db(request) as conn:
                run = RunRepo(conn).get(run_id)
                if run is None:
                    return
                position = _position(run)
                new_events = events_after(conn, run_id, sent_cursor) if position[3] > sent_cursor else []
            if position == seen:
                if idle_limit is not None and loop.time() - last_activity >= idle_limit:
                    app.state.stream_idle_ended = True  # test-only: tells the reader why it ended
                    return
                continue
            last_activity = loop.time()
            seen = position
            for ev in new_events:
                if not budget_left():
                    return
                yield _message("event", run["recovery_epoch"], ev["seq"], ev)
                sent += 1
                sent_cursor = ev["seq"]
            if not budget_left():
                return
            yield _message("sample", run["recovery_epoch"], run["event_cursor"] or 0, _sample_data(run))
            sent += 1
            if run["state"] not in LIVE_STATES:
                return
    finally:
        clock.unsubscribe(on_sample)


@router.get("/{run_id}/stream")
async def stream_run(request: Request, run_id: str) -> StreamingResponse:
    with db(request) as conn:
        if RunRepo(conn).get(run_id) is None:
            raise RunNotFound(run_id)
    last_id = parse_last_event_id(request.headers.get("last-event-id"))
    return StreamingResponse(
        _stream(request, run_id, last_id),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
