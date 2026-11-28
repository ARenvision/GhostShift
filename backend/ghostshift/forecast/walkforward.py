"""Walk-forward (retrospective) evaluation (task 13.8; Requirements 15.8, 13.3).

For step ``t`` the models are trained on ``history[:t]`` only and score
``history[t]``. Nothing is read from or written to the ``forecast`` tables, and
the report is kept separate from the live evaluation in ``evaluate``.
Both methods get the same bounds. The headline comparison uses only the steps
where both methods are available, so both are scored on the same targets.
"""

from __future__ import annotations

import sqlite3
from typing import Any, Sequence

from ghostshift.forecast.baseline import baseline_forecast
from ghostshift.forecast.bounds import apply_bounds
from ghostshift.forecast.evaluate import error_metrics
from ghostshift.forecast.features import (
    OUTCOME_NAMES,
    HistorySummary,
    from_summary_row,
    outcome_vector,
)
from ghostshift.forecast.neural import neural_forecast
from ghostshift.persistence.repositories.history import HistoryRepo

WALK_FORWARD_LABEL = "walk-forward (retrospective), not live saved forecasts"

# forecast outcome key -> (report outcome name, unit); same names as live evaluate
_OUTCOMES = (
    ("n", "defect_count", "count"),
    ("E", "correction_effort_min", "minutes"),
    ("F", "full_stop_min", "minutes"),
    ("S", "slowdown_loss_min", "minutes"),
    ("C", "finish_min", "minutes"),
)
_TIE_TOL = 1e-12


def _better(neural_mae: float | None, baseline_mae: float | None) -> str | None:
    if neural_mae is None or baseline_mae is None:
        return None
    if abs(neural_mae - baseline_mae) <= _TIE_TOL * max(1.0, abs(neural_mae), abs(baseline_mae)):
        return "tie"
    return "neural" if neural_mae < baseline_mae else "baseline"


def _stats(errors: Sequence[float]) -> dict[str, Any]:
    mae, rmse, n = error_metrics(errors)
    return {"mae": mae, "rmse": rmse, "n": n}


def walk_forward(
    history: Sequence[HistorySummary], correction_workers: int, min_train: int = 1
) -> dict[str, Any]:
    """Retrospective evaluation over ``history`` (oldest first). Touches no database."""
    if min_train < 1:
        raise ValueError("min_train must be at least 1")
    runs = list(history)
    steps: list[dict[str, Any]] = []
    for t in range(min_train, len(runs)):
        train = runs[:t]  # strictly earlier runs
        actual = outcome_vector(runs[t])
        nf = neural_forecast(train)
        bf = baseline_forecast(train)
        step: dict[str, Any] = {
            "index": t,
            "train_size": t,
            "actual": {k: float(actual[i]) for i, k in enumerate(OUTCOME_NAMES)},
            "neural": None,
            "baseline": None,
        }
        if nf.status == "available" and nf.raw_prediction is not None:
            step["neural"], _ = apply_bounds(nf.raw_prediction, correction_workers)
        if bf.status == "available":
            step["baseline"], _ = apply_bounds(bf.raw_values, correction_workers)
        steps.append(step)

    shared = [s for s in steps if s["neural"] is not None and s["baseline"] is not None]
    baseline_steps = [s for s in steps if s["baseline"] is not None]

    outcomes: dict[str, dict[str, Any]] = {}
    for key, name, unit in _OUTCOMES:
        per_method = {
            m: _stats([s["actual"][key] - s[m][key] for s in shared])
            for m in ("neural", "baseline")
        }
        for m in per_method.values():
            m["unit"] = unit
        outcomes[name] = {
            "methods": per_method,
            "better_method": _better(per_method["neural"]["mae"], per_method["baseline"]["mae"]),
            # Baseline over every step where it is available (not a method comparison).
            "baseline_all_available_steps": {
                **_stats([s["actual"][key] - s["baseline"][key] for s in baseline_steps]),
                "unit": unit,
            },
        }

    return {
        "label": WALK_FORWARD_LABEL,
        "retrospective": True,
        "live": False,
        "experimental": True,
        "min_train": min_train,
        "n_runs": len(runs),
        "evaluated_indices": [s["index"] for s in steps],
        "baseline_indices": [s["index"] for s in baseline_steps],
        "target_indices": [s["index"] for s in shared],
        "n_scored": len(shared),
        "steps": steps,
        "outcomes": outcomes,
    }


def walk_forward_from_db(
    conn: sqlite3.Connection, comparable_key: str, window: int, correction_workers: int = 1
) -> dict[str, Any]:
    """Read the comparable history and evaluate it. Writes nothing."""
    ch = HistoryRepo(conn).comparable_history(comparable_key, window)
    summaries = [from_summary_row(row) for row in ch.runs]
    report = walk_forward(summaries, correction_workers)
    report["run_ids"] = list(ch.run_ids)
    report["comparable_key"] = comparable_key
    report["window"] = window
    return report
