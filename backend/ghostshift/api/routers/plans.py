"""Plan endpoints (Requirements 10.1-10.3, 10.16, 28.3)."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from ghostshift.api.deps import db, plan_service
from ghostshift.api.errors import ApiError
from ghostshift.api.schemas import CreatePlanRequest, PlanChangeRequest
from ghostshift.persistence.repositories import ForecastRepo, PlanRepo, RunRepo
from ghostshift.services.plans import PlanService

router = APIRouter(prefix="/api/plans")


def _forecast_view(repo: ForecastRepo, row: sqlite3.Row) -> dict[str, Any]:
    fid = row["id"]
    return {
        "id": fid,
        "method": row["method"],
        "status": row["status"],
        "unavailable_reason": row["unavailable_reason"],
        "fallback_identity": row["fallback_identity"],
        "warnings": json.loads(row["warnings_json"] or "[]"),
        "training_example_count": row["training_example_count"],
        "values": [
            {
                "outcome": v["outcome"],
                "raw_value": v["raw_value"],
                "adjusted_value": v["adjusted_value"],
                "unit": v["unit"],
                "adjustments": json.loads(v["adjustments_json"] or "[]"),
            }
            for v in repo.list_values(fid)
        ],
        "categories": [
            {"category": c["category"], "share": c["share"], "expected_count": c["expected_count"]}
            for c in repo.list_categories(fid)
        ],
    }


def target_origin(basis: str, run_origin: str | None) -> str:
    """Where the targets of a Plan came from, as far as the stored records show.

    ``forecast``: copied from the neural or baseline prediction.
    ``script_generated``: a generated Run with basis ``entered``; only
    ``scripts/generate_production_history.py`` creates these, using its nominal
    fallback targets when no forecast is available yet.
    ``stored``: any other ``entered`` targets; the records do not show who supplied them.
    """
    if basis in ("neural", "baseline"):
        return "forecast"
    if run_origin == "generated":
        return "script_generated"
    return "stored"


def plan_view(conn: sqlite3.Connection, svc: PlanService, plan_id: str) -> dict[str, Any]:
    plans = PlanRepo(conn)
    plan = plans.get(plan_id)
    if plan is None:
        raise ApiError("PLAN_NOT_FOUND", f"Plan {plan_id} does not exist.")
    run = RunRepo(conn).get_by_plan(plan_id)
    run_state = run["state"] if run is not None else None
    run_origin = run["origin"] if run is not None else None
    forecasts = ForecastRepo(conn)
    return {
        "plan_id": plan_id,
        "run_id": run["id"] if run is not None else None,
        "run_state": run_state,
        "run_origin": run_origin,
        "window_length": plan["window_length"],
        "eligible_count": plan["eligible_count"],  # used_count at creation
        "history_run_ids": json.loads(plan["history_run_ids_json"]),
        "forecast_fingerprint": plan["forecast_fingerprint"],
        "basis": plan["basis"],
        "target_values": json.loads(plan["target_values_json"]),
        "initial_basis": plan["initial_basis"],
        "initial_target_values": json.loads(plan["initial_target_values_json"]),
        "target_origin": target_origin(plan["basis"], run_origin),
        "initial_target_origin": target_origin(plan["initial_basis"], run_origin),
        "changes": [
            {
                "change_seq": c["change_seq"],
                "changed_at": c["changed_at"],
                "field": c["field"],
                "old_value": c["old_value"],
                "new_value": c["new_value"],
            }
            for c in plans.list_changes(plan_id)
        ],
        "forecasts": [_forecast_view(forecasts, f) for f in forecasts.list_for_plan(plan_id)],
        "stale": svc.stale(plan_id),  # derived, never stored (DDR-16)
        "frozen": plan["frozen_seq"] is not None or run_state != "planned",
        "created_at": plan["created_at"],
    }


@router.post("")
def create_plan(request: Request, body: CreatePlanRequest) -> JSONResponse:
    with db(request) as conn:
        svc = plan_service(request, conn)
        ids = svc.create_plan(body.window_length, body.basis, body.target_values)
        view = plan_view(conn, svc, ids["plan_id"])
    return JSONResponse(status_code=201, content=view)


@router.post("/{plan_id}/changes")
def change_plan(request: Request, plan_id: str, body: PlanChangeRequest) -> dict[str, Any]:
    with db(request) as conn:
        svc = plan_service(request, conn)
        svc.edit_targets(plan_id, body.basis, body.target_values)
        return plan_view(conn, svc, plan_id)


@router.post("/{plan_id}/refresh")
def refresh_plan(request: Request, plan_id: str) -> JSONResponse:
    with db(request) as conn:
        svc = plan_service(request, conn)
        ids = svc.refresh(plan_id)
        view = plan_view(conn, svc, ids["plan_id"])
    return JSONResponse(status_code=201, content=view)


@router.get("/{plan_id}")
def get_plan(request: Request, plan_id: str) -> dict[str, Any]:
    with db(request) as conn:
        return plan_view(conn, plan_service(request, conn), plan_id)
