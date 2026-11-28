"""Per-request database access.

SQLite connections are bound to their creating thread, and sync handlers run in a
thread pool, so each handler opens its own connection inside the handler body.
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from typing import Iterator

from fastapi import Request

from ghostshift.persistence.db import connect
from ghostshift.services.plans import PlanService


@contextmanager
def db(request: Request) -> Iterator[sqlite3.Connection]:
    conn = connect(request.app.state.db_path)
    try:
        yield conn
    finally:
        conn.close()


def plan_service(request: Request, conn: sqlite3.Connection) -> PlanService:
    """PlanService with the app's provider (None selects the production forecaster)."""
    return PlanService(conn, request.app.state.provider)
