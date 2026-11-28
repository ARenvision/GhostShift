"""GET /api/history?window=N (Requirements 12.2, 12.5)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query, Request

from ghostshift.api.deps import db
from ghostshift.engine import units
from ghostshift.engine.config import NORMAL_SCENARIO
from ghostshift.persistence.comparable import build_comparable_key
from ghostshift.persistence.db import unit_of_work
from ghostshift.persistence.repositories import HistoryRepo
from ghostshift.services.plans import ENGINE_VERSION, MAX_WINDOW, MIN_WINDOW

router = APIRouter(prefix="/api")


def _summary(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "run_id": row["id"],
        "origin": row["origin"],
        "completion_seq": row["completion_seq"],
        "defect_count": row["defect_count"],
        "t_line_ticks": row["t_line_ticks"],
        "t_finish_ticks": row["t_finish_ticks"],
        "finish_min": units.ticks_to_minutes_float(row["t_finish_ticks"]),
        "correction_effort_min": units.ticks_to_minutes_float(row["correction_work_ticks"]),
        "full_stop_min": units.ticks_to_minutes_float(row["full_stop_ticks"]),
        "slowdown_loss_min": units.ticks_to_minutes_float(row["slowdown_loss_ticks"]),
        "interruption_count": row["interruption_count"],
    }


@router.get("/history")
def get_history(
    request: Request, window: int = Query(default=MIN_WINDOW, ge=MIN_WINDOW, le=MAX_WINDOW)
) -> dict[str, Any]:
    key = build_comparable_key(NORMAL_SCENARIO, ENGINE_VERSION)
    with db(request) as conn:
        with unit_of_work(conn, write=False):
            history = HistoryRepo(conn).comparable_history(key, window)
    return {
        "window_length": window,
        "used_count": history.used_count,  # "using m of N" (12.5)
        "run_ids": list(history.run_ids),  # oldest first
        "runs": [_summary(r) for r in history.runs],
    }
