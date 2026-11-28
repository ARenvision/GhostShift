"""Live forecast evaluation arithmetic (task 13.7, Requirements 15.3-15.7, 15.9,
15.11, 14.13).

Reads the ``v_forecast_error`` view (migration 0003). The view already limits
scoring to completed Target_Runs whose neural and baseline forecasts are both
available and were saved before execution, and it converts actual minutes in SQL
(``ticks / 600.0``). This module only aggregates; it never writes.

Bounded (adjusted) predictions are primary; raw predictions are secondary.
The report names the method with the lower MAE per outcome, ``"tie"`` when
equal, and never requires the neural model to win.
"""

from __future__ import annotations

import math
import sqlite3
from typing import Any, Sequence

OUTCOMES = (
    "defect_count",
    "correction_effort_min",
    "full_stop_min",
    "slowdown_loss_min",
    "finish_min",
)
METHODS = ("neural", "baseline")
BASES = ("bounded", "raw")
SMALL_SAMPLE_THRESHOLD = 30  # fewer scored Target_Runs than this is a small sample

_UNITS = {
    "defect_count": "count",
    "correction_effort_min": "minutes",
    "full_stop_min": "minutes",
    "slowdown_loss_min": "minutes",
    "finish_min": "minutes",
}


def error_metrics(errors: Sequence[float]) -> tuple[float | None, float | None, int]:
    """Return ``(mae, rmse, n)``. ``(None, None, 0)`` for no errors."""
    n = len(errors)
    if n == 0:
        return None, None, 0
    mae = sum(abs(e) for e in errors) / n
    rmse = math.sqrt(sum(e * e for e in errors) / n)
    return mae, rmse, n


def mae(predicted: Sequence[float], actual: Sequence[float]) -> float:
    value, _, n = error_metrics([a - p for p, a in zip(predicted, actual, strict=True)])
    if n == 0:
        raise ValueError("no errors to score")
    return value  # type: ignore[return-value]


def rmse(predicted: Sequence[float], actual: Sequence[float]) -> float:
    _, value, n = error_metrics([a - p for p, a in zip(predicted, actual, strict=True)])
    if n == 0:
        raise ValueError("no errors to score")
    return value  # type: ignore[return-value]


def _better(neural_mae: float | None, baseline_mae: float | None) -> str | None:
    if neural_mae is None or baseline_mae is None:
        return None
    if math.isclose(neural_mae, baseline_mae, rel_tol=1e-12, abs_tol=1e-12):
        return "tie"
    return "neural" if neural_mae < baseline_mae else "baseline"


def evaluate(conn: sqlite3.Connection, basis: str = "bounded") -> dict[str, Any]:
    """Build the evaluation report for ``basis`` ('bounded' primary, 'raw' secondary)."""
    if basis not in BASES:
        raise ValueError(f"basis must be one of {BASES}, got {basis!r}")
    pred_col = f"predicted_{basis}"
    signed_col = f"signed_error_{basis}"
    abs_col = f"abs_error_{basis}"
    rows = conn.execute(
        f"SELECT run_id, method, outcome, {pred_col} AS predicted, actual, "
        f"{signed_col} AS signed, {abs_col} AS abs_error "
        "FROM v_forecast_error ORDER BY run_id, method, outcome"
    ).fetchall()

    # Shared Target_Runs: runs with rows for both methods (the view guarantees it;
    # re-checked here so the report can never mix different run sets).
    by_run: dict[str, set[str]] = {}
    for r in rows:
        by_run.setdefault(r[0], set()).add(r[1])
    shared = sorted(rid for rid, methods in by_run.items() if set(METHODS) <= methods)
    shared_set = set(shared)

    outcomes: dict[str, dict[str, Any]] = {}
    for outcome in OUTCOMES:
        methods: dict[str, dict[str, Any]] = {}
        for method in METHODS:
            items = [
                {
                    "run_id": r[0],
                    "predicted": r[3],
                    "actual": r[4],
                    "signed": r[5],
                    "abs": r[6],
                }
                for r in rows
                if r[1] == method and r[2] == outcome and r[0] in shared_set
            ]
            mae_v, rmse_v, n = error_metrics([i["signed"] for i in items])
            methods[method] = {
                "n_scored": n,
                "mae": mae_v,
                "rmse": rmse_v,
                "unit": _UNITS[outcome],
                "errors": [
                    (i["run_id"], i["predicted"], i["actual"], i["signed"], i["abs"])
                    for i in items
                ],
            }
        outcomes[outcome] = {
            "methods": methods,
            "better_method": _better(methods["neural"]["mae"], methods["baseline"]["mae"]),
        }

    n_runs = len(shared)
    return {
        "basis": basis,
        "primary": basis == "bounded",
        "label": (
            "bounded (adjusted) predictions, primary evaluation"
            if basis == "bounded"
            else "raw predictions, before bounds, not the primary evaluation"
        ),
        "target_run_ids": shared,
        "n_scored": n_runs,
        "small_sample": n_runs < SMALL_SAMPLE_THRESHOLD,
        "experimental": True,
        "outcomes": outcomes,
    }
