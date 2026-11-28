"""Evaluation endpoints (Requirements 14.13, 15.7, 15.8, 15.9).

``GET /api/evaluation`` is the live saved-forecast evaluation: bounded (primary) by
default, raw on request. The walk-forward check lives on its own path and writes nothing.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Query, Request

from ghostshift.api.deps import db
from ghostshift.engine.config import NORMAL_SCENARIO
from ghostshift.forecast.evaluate import evaluate
from ghostshift.forecast.walkforward import walk_forward_from_db
from ghostshift.persistence.comparable import build_comparable_key
from ghostshift.persistence.db import unit_of_work
from ghostshift.services.plans import ENGINE_VERSION, MAX_WINDOW, MIN_WINDOW

router = APIRouter(prefix="/api/evaluation")


@router.get("")
def get_evaluation(
    request: Request, basis: Literal["bounded", "raw"] = "bounded"
) -> dict[str, Any]:
    with db(request) as conn:
        with unit_of_work(conn, write=False):
            return evaluate(conn, basis)


@router.get("/walk-forward")
def get_walk_forward(
    request: Request, window: int = Query(default=MAX_WINDOW, ge=MIN_WINDOW, le=MAX_WINDOW)
) -> dict[str, Any]:
    key = build_comparable_key(NORMAL_SCENARIO, ENGINE_VERSION)
    with db(request) as conn:
        with unit_of_work(conn, write=False):
            return walk_forward_from_db(
                conn, key, window, NORMAL_SCENARIO.correction_workers
            )
