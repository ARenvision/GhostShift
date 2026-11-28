"""Mutation gate for every mutating API request (DDR-18).

Each non-GET request under /api, except /api/workspace itself, holds a WorkspaceGate mutation slot
for its whole duration (plans, run lifecycle, playback speed, replay). While a workspace switch
holds the gate, such requests are refused at once with 409 WORKSPACE_SWITCHING, and the switch
waits for in-flight ones to finish before archiving.
"""

from __future__ import annotations

from typing import Any

from starlette.responses import JSONResponse

from ghostshift.api.errors import error_body
from ghostshift.services.workspace import WorkspaceError, WorkspaceGate

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def is_gated(method: str, path: str) -> bool:
    return method not in SAFE_METHODS and path.startswith("/api/") and not path.startswith("/api/workspace")


class MutationGateMiddleware:
    def __init__(self, app: Any, gate: WorkspaceGate) -> None:
        self.app = app
        self.gate = gate

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http" or not is_gated(scope["method"], scope["path"]):
            await self.app(scope, receive, send)
            return
        try:
            self.gate.enter_mutation()
        except WorkspaceError as exc:
            response = JSONResponse(status_code=409, content=error_body(exc.code, exc.message, {"step": exc.step}))
            await response(scope, receive, send)
            return
        try:
            await self.app(scope, receive, send)
        finally:
            self.gate.exit_mutation()
