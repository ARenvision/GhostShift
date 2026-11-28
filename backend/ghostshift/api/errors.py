"""Error body and exception mapping (Requirements 10.15, 28.3; design "Backend API").

Every error response is ``{"code": ..., "message": ..., "details": {...}}``.
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from ghostshift.services.plans import PlanError
from ghostshift.services.runs import RunError

STATUS_BY_CODE: dict[str, int] = {
    # 404
    "PLAN_NOT_FOUND": 404,
    "RUN_NOT_FOUND": 404,
    "NOT_FOUND": 404,
    "ARCHIVE_NOT_FOUND": 404,
    # Workspace (DDR-18)
    "WORKSPACE_BUSY": 409,
    "WORKSPACE_SWITCHING": 409,
    "WORKSPACE_ARCHIVE_FAILED": 500,
    "WORKSPACE_INIT_FAILED": 500,
    # 409 (design: Backend API and failure table)
    "PLAN_FROZEN": 409,
    "NOT_PLANNED": 409,
    "BASIS_UNAVAILABLE": 409,
    "ACTIVE_RUN_EXISTS": 409,
    "STALE_FORECAST": 409,
    "ALREADY_STARTED": 409,
    "ILLEGAL_TRANSITION": 409,
    "RUN_NOT_COMPLETED": 409,
    "CURSOR_AHEAD": 409,
    # 422
    "INVALID_WINDOW": 422,
    "INVALID_BASIS": 422,
    "INVALID_TARGET": 422,
    "VALIDATION_ERROR": 422,
}


class ApiError(Exception):
    """An API-level error raised by a handler."""

    def __init__(self, code: str, message: str = "", details: dict[str, Any] | None = None) -> None:
        super().__init__(message or code)
        self.code = code
        self.message = message or code
        self.details = details or {}


def error_body(code: str, message: str, details: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"code": code, "message": message, "details": details or {}}


def _response(code: str, message: str, details: dict[str, Any] | None = None,
              status: int | None = None) -> JSONResponse:
    return JSONResponse(
        status_code=status or STATUS_BY_CODE.get(code, 500),
        content=error_body(code, message, details),
    )


def _service_message(exc: Exception, code: str) -> str:
    text = str(exc)
    prefix = f"{code}: "
    return text[len(prefix):] if text.startswith(prefix) else text


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(_: Request, exc: ApiError) -> JSONResponse:
        return _response(exc.code, exc.message, exc.details)

    @app.exception_handler(PlanError)
    async def _plan_error(_: Request, exc: PlanError) -> JSONResponse:
        return _response(exc.code, _service_message(exc, exc.code))

    @app.exception_handler(RunError)
    async def _run_error(_: Request, exc: RunError) -> JSONResponse:
        details: dict[str, Any] = {}
        active = getattr(exc, "active_run_id", None)
        if active is not None:
            details["active_run_id"] = active
        return _response(exc.code, _service_message(exc, exc.code), details)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [
            {"loc": [str(p) for p in e.get("loc", ())], "type": e.get("type"), "msg": e.get("msg")}
            for e in exc.errors()
        ]
        return _response("VALIDATION_ERROR", "The request is not valid.", {"errors": errors})

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = "NOT_FOUND" if exc.status_code == 404 else f"HTTP_{exc.status_code}"
        return _response(code, str(exc.detail), status=exc.status_code)
