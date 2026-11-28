"""Run completion (T3), immediate finish and idempotent completion (task 12.6).

Requirements 10.9, 10.10, 11.14, 11.20, 17.6, 17.13, 8.13. The summary and the
staffing analysis are computed from the stored Timeline rows (never redrawn from
the seed), checked against the Run's ``realization_hash``, and written with the
``running -> completed`` move and ``completion_seq`` in one transaction.
"""

from __future__ import annotations

import dataclasses
import json
import sqlite3
from datetime import datetime, timezone
from fractions import Fraction
from typing import Any

from ghostshift.engine import units
from ghostshift.engine.config import (
    CATEGORY_COUNT,
    NORMAL_SCENARIO,
    DefectSpec,
    InterruptionSpec,
    Realization,
    ScenarioSpec,
)
from ghostshift.engine.metrics import metrics
from ghostshift.engine.realization import realization_hash
from ghostshift.engine.simulate import Timeline
from ghostshift.engine.staffing import staffing_analysis
from ghostshift.persistence.db import next_seq, unit_of_work
from ghostshift.persistence.repositories import PlanRepo, RunRepo
from ghostshift.persistence.repositories.analysis import AnalysisRepo
from ghostshift.persistence.repositories.summary import SummaryRepo
from ghostshift.services.playback import cursor_for_tick, load_timeline
from ghostshift.services.runs import IllegalTransition, RunError, RunNotFound

SCHEMA_VERSION = 1


class RealizationMismatch(RunError):
    def __init__(self, run_id: str) -> None:
        super().__init__("REALIZATION_MISMATCH", run_id)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _json_value(value: Any) -> Any:
    if isinstance(value, Fraction):
        return {"numerator": value.numerator, "denominator": value.denominator}
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: _json_value(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, (list, tuple)):
        return [_json_value(v) for v in value]
    return value


def stored_timeline(conn: sqlite3.Connection, run_id: str, spec: ScenarioSpec) -> Timeline:
    """Timeline rebuilt from stored rows, verified against the realization hash."""
    run = RunRepo(conn).get(run_id)
    tl = load_timeline(conn, run_id)
    real = Realization(
        defects=tuple(
            DefectSpec(p.package_id, p.category, p.duration_ticks)
            for p in tl.packages
            if p.affected
        ),
        interruptions=tuple(
            InterruptionSpec(i.event_id, i.checkpoint_package, i.kind, i.elapsed_ticks)
            for i in tl.interruptions
        ),
    )
    if realization_hash(real) != run["realization_hash"]:
        raise RealizationMismatch(run_id)
    # The worker count is the scenario's (PD-1), not the count of workers that got work.
    return dataclasses.replace(tl, workers=spec.correction_workers)


def build_summary_row(run_id: str, tl: Timeline, spec: ScenarioSpec, now: str) -> dict[str, Any]:
    m = metrics(tl, spec)
    totals = {str(c): 0 for c in range(1, CATEGORY_COUNT + 1)}
    for p in tl.packages:
        if p.affected:
            totals[str(p.category)] += 1
    return {
        "run_id": run_id,
        "schema_version": SCHEMA_VERSION,
        "t_line_ticks": m.t_line,
        "t_finish_ticks": m.t_finish,
        "correction_work_ticks": m.correction_load_ticks,
        "defect_count": sum(totals.values()),
        "category_totals_json": json.dumps(totals, sort_keys=True),
        "full_stop_ticks": m.full_stop_ticks,
        "slowdown_loss_ticks": m.slowdown_loss_ticks,
        "interruption_count": len(tl.interruptions),
        "queue_peak": m.queue_peak,
        "accepted_at_shift_end": m.accepted_at_shift_end,
        "empty_schedule": 1 if m.empty_schedule else 0,
        "metrics_json": json.dumps(m.to_json(), sort_keys=True),
        "created_at": now,
    }


def build_staffing_row(
    run_id: str, tl: Timeline, spec: ScenarioSpec, plan: sqlite3.Row, summary: dict[str, Any]
) -> dict[str, Any]:
    s = staffing_analysis(tl, spec)
    result = _json_value(s)
    # Actuals joined to the saved Plan and its predictions (Requirement 8.13).
    result["plan_vs_actual"] = {
        "plan_id": plan["id"],
        "basis": plan["basis"],
        "target_values": json.loads(plan["target_values_json"]),
        "actual": {
            "defect_count": summary["defect_count"],
            "correction_effort_min": _json_value(
                units.ticks_to_minutes(summary["correction_work_ticks"])
            ),
            "full_stop_min": _json_value(units.ticks_to_minutes(summary["full_stop_ticks"])),
            "slowdown_loss_min": _json_value(
                units.ticks_to_minutes(summary["slowdown_loss_ticks"])
            ),
            "finish_min": _json_value(units.ticks_to_minutes(summary["t_finish_ticks"])),
        },
    }
    late = [_json_value(p) for p in s.late_packages]
    return {
        "run_id": run_id,
        "constraint_kind": s.constraint,
        "late_packages_json": json.dumps(late) if s.constraint else None,
        "min_workers": s.r_min,
        "additional_employees": s.additional_employees,
        "capacity_reference": s.capacity_reference,
        "result_json": json.dumps(result, sort_keys=True),
    }


def complete_run(
    conn: sqlite3.Connection,
    run_id: str,
    spec: ScenarioSpec = NORMAL_SCENARIO,
    *,
    finish: bool = False,
) -> sqlite3.Row:
    """T3. Returns the stored run_summary row. Repeating on a completed Run writes nothing."""
    with unit_of_work(conn, write=True):
        runs = RunRepo(conn)
        run = runs.get(run_id)
        if run is None:
            raise RunNotFound(run_id)
        if run["state"] == "completed":
            return SummaryRepo(conn).get(run_id)
        if run["state"] != "running":
            raise IllegalTransition(run["state"])

        tl = stored_timeline(conn, run_id, spec)
        now = _now()
        summary = build_summary_row(run_id, tl, spec, now)
        plan = PlanRepo(conn).get(run["plan_id"])
        staffing = build_staffing_row(run_id, tl, spec, plan, summary)

        extra: dict[str, Any] = {}
        if finish:
            extra = {
                "clock_ticks": tl.t_finish,
                "event_cursor": cursor_for_tick(tl, tl.t_finish),
            }
        SummaryRepo(conn).insert(summary)
        AnalysisRepo(conn).insert_staffing_analysis(staffing)
        try:
            runs.set_state(
                run_id,
                "completed",
                completion_seq=next_seq(conn),
                completed_at=now,
                ended_at=now,
                sample_id=(run["sample_id"] or 0) + 1,
                **extra,
            )
        except sqlite3.IntegrityError as exc:
            if "ILLEGAL_TRANSITION" in str(exc):
                raise IllegalTransition(run["state"]) from exc
            raise
    return SummaryRepo(conn).get(run_id)
