"""FastAPI app factory (task 15.1).

``create_app(db_path, provider)`` builds the app. The lifespan runs crash recovery
(``recover_on_startup``, Requirement 11.10) before the first request is served.
``provider=None`` selects the production forecaster inside ``PlanService``.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from ghostshift import PROJECT_ROOT

from ghostshift.api.errors import install_error_handlers
from ghostshift.api.clock_host import ClockHost
from ghostshift.api.routers import analysis, config, evaluation, health, history, plans, runs, stream, workspace
from ghostshift.api.workspace_middleware import MutationGateMiddleware
from ghostshift.services.workspace import WorkspaceGate
from ghostshift.persistence.db import connect, default_db_path
from ghostshift.services.plans import ForecastProvider
from ghostshift.services.recovery import recover_on_startup


def create_app(
    db_path: str | Path | None = None, provider: ForecastProvider | None = None
) -> FastAPI:
    path = Path(db_path) if db_path is not None else default_db_path()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        conn = connect(path)  # creates the data directory and applies migrations
        try:
            app.state.recovery_outcomes = recover_on_startup(conn)
        finally:
            conn.close()
        host = ClockHost(connect(path))
        app.state.clock_host = host
        try:
            yield
        finally:
            host.close()

    app = FastAPI(title="GhostShift", lifespan=lifespan)
    app.state.db_path = path
    app.state.provider = provider
    app.state.recovery_outcomes = []
    # DDR-18: one gate shared by every mutating request and the workspace switch.
    app.state.workspace_gate = WorkspaceGate()
    app.add_middleware(MutationGateMiddleware, gate=app.state.workspace_gate)
    install_error_handlers(app)
    for module in (health, config, history, plans, runs, stream, analysis, evaluation, workspace):
        app.include_router(module.router)
    # Serve the prebuilt frontend (DDR-11). Mounted last so /api routes win.
    dist = PROJECT_ROOT / "frontend" / "dist"
    if (dist / "index.html").is_file():
        app.mount("/", StaticFiles(directory=str(dist), html=True), name="frontend")
    return app
