"""Workspace endpoints (DDR-18, Requirement 31): status and archives, Start fresh, restore.

Handlers are synchronous, so they run in the thread pool: waiting for in-flight mutations to finish
never blocks the event loop that serves the run clock and the other handlers.
"""

from __future__ import annotations

from typing import Any, NoReturn

from fastapi import APIRouter, Request

from ghostshift.api.errors import ApiError
from ghostshift.api.schemas import RestoreRequest
from ghostshift.services import workspace as ws

router = APIRouter(prefix="/api/workspace")


def _clock_busy(request: Request) -> str | None:
    task = request.app.state.clock_host.clock._task
    return ws.BUSY_MESSAGE if task is not None and not task.done() else None


def _fail(exc: ws.WorkspaceError) -> NoReturn:
    raise ApiError(exc.code, exc.message, {"step": exc.step}) from exc


@router.get("")
def get_workspace(request: Request) -> dict[str, Any]:
    state = request.app.state
    return ws.workspace_status(state.db_path, state.workspace_gate, lambda: _clock_busy(request))


@router.post("/fresh")
def start_fresh(request: Request) -> dict[str, Any]:
    state = request.app.state
    try:
        return ws.start_fresh(state.db_path, state.workspace_gate, busy_check=lambda: _clock_busy(request))
    except ws.WorkspaceError as exc:
        _fail(exc)


@router.post("/restore")
def restore(request: Request, body: RestoreRequest) -> dict[str, Any]:
    state = request.app.state
    try:
        return ws.restore_archive(
            state.db_path, state.workspace_gate, body.archive_id, busy_check=lambda: _clock_busy(request)
        )
    except ws.WorkspaceError as exc:
        _fail(exc)
