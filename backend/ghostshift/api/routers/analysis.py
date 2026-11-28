"""Summary, staffing, and replay endpoints (Requirements 9.1, 9.10, 9.12, 24.2, 24.6, 20.18).

Summary and staffing reads require a completed Run (409 ``RUN_NOT_COMPLETED``), so no
summary value is revealed early. Replay results go only to ``whatif_result`` and carry
``NOT_PRODUCTION_LABEL``. Design "Backend API" lists no what-if endpoint, so none is added.
"""

from __future__ import annotations

import json
import sqlite3
from fractions import Fraction
from typing import Any

from fastapi import APIRouter, Request

from ghostshift.api.deps import db
from ghostshift.engine import units
from ghostshift.persistence.repositories import RunRepo
from ghostshift.persistence.repositories.analysis import AnalysisRepo
from ghostshift.persistence.repositories.summary import SummaryRepo
from ghostshift.services.analysis import ReplayService
from ghostshift.services.runs import RunError, RunNotFound

router = APIRouter(prefix="/api/runs")

LABOR_LABEL = "modeled assigned employee-hours"


def _minutes(ticks: int) -> dict[str, int]:
    value = units.ticks_to_minutes(ticks)
    return {"numerator": value.numerator, "denominator": value.denominator}


def _exact(value: Any) -> Fraction:
    if isinstance(value, dict):
        return Fraction(value["numerator"], value["denominator"])
    return Fraction(value)  # int or float, converted exactly


def plan_variance(plan_comparison: dict[str, Any] | None) -> dict[str, Any] | None:
    """Actual minus target per outcome present in both blocks, computed at read time.

    Minute outcomes return an exact ``{numerator, denominator}`` pair. ``defect_count``
    returns an int (a pair only when the saved target is not a whole number).
    """
    if not plan_comparison:
        return None
    targets = plan_comparison.get("target_values") or {}
    actual = plan_comparison.get("actual") or {}
    variance: dict[str, Any] = {}
    for outcome, a in actual.items():
        if outcome not in targets or a is None or targets[outcome] is None:
            continue
        diff = _exact(a) - _exact(targets[outcome])
        if outcome == "defect_count" and diff.denominator == 1:
            variance[outcome] = diff.numerator
        else:
            variance[outcome] = {"numerator": diff.numerator, "denominator": diff.denominator}
    return {**plan_comparison, "variance": variance}


def _completed(conn: sqlite3.Connection, run_id: str) -> None:
    run = RunRepo(conn).get(run_id)
    if run is None:
        raise RunNotFound(run_id)
    if run["state"] != "completed":
        raise RunError("RUN_NOT_COMPLETED", run_id)


@router.get("/{run_id}/summary")
async def get_summary(request: Request, run_id: str) -> dict[str, Any]:
    with db(request) as conn:
        _completed(conn, run_id)
        s = SummaryRepo(conn).get(run_id)
        if s is None:
            raise RunError("RUN_NOT_COMPLETED", run_id)
        staffing = AnalysisRepo(conn).get_staffing_analysis(run_id)
        plan_vs_actual = (
            json.loads(staffing["result_json"]).get("plan_vs_actual") if staffing else None
        )
        return {
            "run_id": run_id,
            "labor_label": LABOR_LABEL,
            "t_line_ticks": s["t_line_ticks"],
            "t_finish_ticks": s["t_finish_ticks"],
            "finish_min": _minutes(s["t_finish_ticks"]),
            "correction_work_ticks": s["correction_work_ticks"],
            "correction_effort_min": _minutes(s["correction_work_ticks"]),
            "defect_count": s["defect_count"],
            "category_totals": json.loads(s["category_totals_json"]),
            "full_stop_ticks": s["full_stop_ticks"],
            "full_stop_min": _minutes(s["full_stop_ticks"]),
            "slowdown_loss_ticks": s["slowdown_loss_ticks"],
            "slowdown_loss_min": _minutes(s["slowdown_loss_ticks"]),
            "interruption_count": s["interruption_count"],
            "queue_peak": s["queue_peak"],
            "accepted_at_shift_end": s["accepted_at_shift_end"],
            "empty_schedule": bool(s["empty_schedule"]),
            "metrics": json.loads(s["metrics_json"]),
            "plan_comparison": plan_variance(plan_vs_actual),
        }


@router.get("/{run_id}/staffing")
async def get_staffing(request: Request, run_id: str) -> dict[str, Any]:
    with db(request) as conn:
        _completed(conn, run_id)
        row = AnalysisRepo(conn).get_staffing_analysis(run_id)
        if row is None:
            raise RunError("RUN_NOT_COMPLETED", run_id)
        return {
            "run_id": run_id,
            "labor_label": LABOR_LABEL,
            "constraint_kind": row["constraint_kind"],
            "min_workers": row["min_workers"],
            "additional_employees": row["additional_employees"],
            "capacity_reference": row["capacity_reference"],
            "late_packages": (
                json.loads(row["late_packages_json"]) if row["late_packages_json"] else None
            ),
            "analysis": json.loads(row["result_json"]),
        }


@router.post("/{run_id}/replay")
async def replay_run(request: Request, run_id: str) -> dict[str, Any]:
    """Replay from the stored Realization and compare with the stored summary."""
    with db(request) as conn:
        return ReplayService(conn).replay(run_id)
