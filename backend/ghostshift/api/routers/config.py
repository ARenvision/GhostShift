"""GET /api/config: the fixed standard scenario and Methodology_Panel text (read only, 1.11)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from ghostshift.engine import units
from ghostshift.engine.config import (
    AFFECTED_COUNT_RANGE,
    CHECKPOINT_PACKAGES,
    DEFECT_SECONDS_RANGE,
    ERROR_CATEGORIES,
    INTERRUPTION_SECONDS_RANGES,
    NORMAL_SCENARIO,
)
from ghostshift.engine.realization import CHECKPOINT_OCCURS_BOUND
from ghostshift.forecast.baseline import BASELINE_MIN_RUNS
from ghostshift.forecast.neural import MIN_COMPARABLE_RUNS
from ghostshift.services.plans import ENGINE_VERSION, MAX_WINDOW, MIN_WINDOW

router = APIRouter(prefix="/api")

LABOR_LABEL = "modeled assigned employee-hours"


def _distributions_text() -> list[str]:
    spec = NORMAL_SCENARIO
    lo, hi = AFFECTED_COUNT_RANGE
    d_lo, d_hi = DEFECT_SECONDS_RANGE
    lines = [
        f"Each shift has exactly {spec.package_count} packages.",
        f"Between {lo} and {hi} packages are affected, chosen uniformly without replacement.",
        "Each affected package gets one of "
        f"{len(ERROR_CATEGORIES)} error categories, chosen uniformly.",
        f"Each correction takes {d_lo} to {d_hi} seconds, chosen uniformly in whole seconds.",
        "After each of packages "
        + ", ".join(str(c) for c in CHECKPOINT_PACKAGES)
        + f", an interruption occurs with probability 1/{CHECKPOINT_OCCURS_BOUND} (PD-3).",
    ]
    for kind, (s_lo, s_hi) in INTERRUPTION_SECONDS_RANGES.items():
        label = kind.replace("_", " ")
        lines.append(f"A {label} lasts {s_lo} to {s_hi} seconds, chosen uniformly.")
    lines.append(
        f"A production slowdown runs the line at {spec.slowdown_speed.numerator}/"
        f"{spec.slowdown_speed.denominator} speed."
    )
    return lines


@router.get("/config")
def get_config() -> dict[str, Any]:
    spec = NORMAL_SCENARIO
    return {
        "engine_version": ENGINE_VERSION,
        "scenario": {
            "name": "standard",
            "package_count": spec.package_count,
            "line_interval_ticks": spec.line_interval_ticks,
            "line_operators": spec.line_operators,  # PD-1
            "correction_workers": spec.correction_workers,  # PD-1
            "shift_ticks": spec.shift_ticks,
            "ideal_line_ticks": units.IDEAL_LINE_TICKS,  # PD-2
            "ticks_per_second": units.TICKS_PER_SECOND,
            "slowdown_speed": [spec.slowdown_speed.numerator, spec.slowdown_speed.denominator],
        },
        "history_window": {"min": MIN_WINDOW, "max": MAX_WINDOW},
        # Fewest comparable runs each forecast needs. Neural may still be unavailable
        # above this count if the fit fails; the plan reports the actual status.
        "forecast_requirements": {
            "baseline_min_runs": BASELINE_MIN_RUNS,
            "neural_min_runs": MIN_COMPARABLE_RUNS,
        },
        "error_categories": {str(k): v for k, v in ERROR_CATEGORIES.items()},
        "distributions_text": _distributions_text(),
        "labor_label": LABOR_LABEL,
    }
