"""Run lifecycle endpoints (Requirements 10.12-10.15, 11.4, 11.5, 11.13, 17.5, 17.6, 16.13).

Handlers are ``async`` so they run on the event loop thread, where the app's single
RunClock lives. Each handler opens its own short-lived connection and finishes its
database work before returning, so handlers and clock samples never interleave.
Responses never include the Root_Seed, the Realization hash, or unrevealed timeline data.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from fastapi import APIRouter, Query, Request

from ghostshift.api.deps import db
from ghostshift.api.errors import ApiError
from ghostshift.api.schemas import PlaybackRequest
from ghostshift.persistence.db import unit_of_work
from ghostshift.persistence.repositories import RunRepo
from ghostshift.api.snapshot_view import committed_snapshot
from ghostshift.services.playback import events_after
from ghostshift.services.runs import IllegalTransition, RunNotFound, RunService

router = APIRouter(prefix="/api/runs")


def _summary(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "run_id": row["id"],
        "plan_id": row["plan_id"],
        "origin": row["origin"],
        "state": row["state"],
        "playback_speed": row["playback_speed"],
        "created_at": row["created_at"],
        "started_at": row["started_at"],
        "completed_at": row["completed_at"],
        "ended_at": row["ended_at"],
    }


def run_view(conn: sqlite3.Connection, run_id: str) -> dict[str, Any]:
    """Run state plus the Playback_Snapshot once the Run has started."""
    row = RunRepo(conn).get(run_id)
    if row is None:
        raise RunNotFound(run_id)
    view = _summary(row)
    view["snapshot"] = committed_snapshot(conn, run_id, row)
    return view


def _host(request: Request):
    return request.app.state.clock_host


@router.get("/active")
async def get_active(request: Request) -> dict[str, Any] | None:
    with db(request) as conn:
        row = RunRepo(conn).get_active()
        return run_view(conn, row["id"]) if row is not None else None


@router.get("")
async def list_runs(request: Request, state: str | None = None) -> dict[str, Any]:
    with db(request) as conn:
        return {"runs": [_summary(r) for r in RunRepo(conn).list(state)]}


def _committed_snapshot(conn: sqlite3.Connection, run_id: str) -> dict[str, Any] | None:
    """Snapshot at the committed position; None for a planned Run (no Realization yet)."""
    row = RunRepo(conn).get(run_id)
    if row is None:
        raise RunNotFound(run_id)
    return committed_snapshot(conn, run_id, row)


@router.get("/{run_id}/snapshot")
async def get_snapshot(request: Request, run_id: str) -> dict[str, Any] | None:
    with db(request) as conn:
        return _committed_snapshot(conn, run_id)


@router.get("/{run_id}/events")
async def get_events(
    request: Request,
    run_id: str,
    after: int = Query(0, ge=0),
    limit: int = Query(500, ge=1, le=500),
) -> dict[str, Any]:
    """Revealed events with after < seq <= committed event_cursor (Reveal rule, DDR-13)."""
    with db(request) as conn:
        run = RunRepo(conn).get(run_id)
        if run is None:
            raise RunNotFound(run_id)
        cursor = run["event_cursor"] or 0
        if after > cursor:
            raise ApiError(
                "CURSOR_AHEAD",
                "The requested cursor is ahead of the committed event cursor.",
                {"snapshot": _committed_snapshot(conn, run_id)},
            )
        events = events_after(conn, run_id, after) if run["realization_hash"] else []
        return {
            "epoch": run["recovery_epoch"],
            "sample_id": run["sample_id"],
            "clock_ticks": run["clock_ticks"] or 0,
            "event_cursor": cursor,
            "events": events[:limit],
            "has_more": len(events) > limit,
        }


@router.get("/{run_id}")
async def get_run(request: Request, run_id: str) -> dict[str, Any]:
    with db(request) as conn:
        return run_view(conn, run_id)


@router.post("/{run_id}/start")
async def start_run(request: Request, run_id: str) -> dict[str, Any]:
    with db(request) as conn:
        RunService(conn).start(run_id)
        _host(request).attach_active()
        return run_view(conn, run_id)


@router.post("/{run_id}/pause")
async def pause_run(request: Request, run_id: str) -> dict[str, Any]:
    with db(request) as conn:
        host = _host(request)
        run = RunRepo(conn).get(run_id)
        if run is not None and host.clock.run_id == run_id:
            host.detach()  # stop sampling first so the stored position is the last sample
        try:
            RunService(conn).pause(run_id)
        except Exception:
            host.attach_active()
            raise
        return run_view(conn, run_id)


@router.post("/{run_id}/resume")
async def resume_run(request: Request, run_id: str) -> dict[str, Any]:
    with db(request) as conn:
        RunService(conn).resume(run_id)
        _host(request).attach_active()
        return run_view(conn, run_id)


@router.post("/{run_id}/cancel")
async def cancel_run(request: Request, run_id: str) -> dict[str, Any]:
    with db(request) as conn:
        host = _host(request)
        if host.clock.run_id == run_id:
            host.detach()
        try:
            RunService(conn).cancel(run_id)
        except Exception:
            host.attach_active()
            raise
        return run_view(conn, run_id)


@router.post("/{run_id}/finish")
async def finish_run(request: Request, run_id: str) -> dict[str, Any]:
    with db(request) as conn:
        host = _host(request)
        if host.clock.run_id == run_id:
            host.detach()
        try:
            RunService(conn).finish(run_id)
        except Exception:
            host.attach_active()
            raise
        return run_view(conn, run_id)


@router.post("/{run_id}/playback")
async def set_playback(request: Request, run_id: str, body: PlaybackRequest) -> dict[str, Any]:
    """Presentation speed only: no change to the Realization, timeline, or cursor."""
    with db(request) as conn:
        run = RunRepo(conn).get(run_id)
        if run is None:
            raise RunNotFound(run_id)
        if run["state"] not in ("planned", "running", "paused"):
            raise IllegalTransition(run["state"])
        if not _host(request).set_speed(run_id, body.speed):
            with unit_of_work(conn, write=True):
                RunRepo(conn).set_playback_speed(run_id, body.speed)
        return run_view(conn, run_id)
