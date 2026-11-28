"""Baseline_Forecast (Requirement 14.1).

Arithmetic mean of each outcome over all runs of the History_Window.
Available from one run; unavailable with zero runs.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from ghostshift.forecast.features import OUTCOME_NAMES, HistorySummary, outcome_vector

AVAILABLE = "available"
UNAVAILABLE = "unavailable"
# Fewest comparable runs the baseline needs (exposed through GET /api/config).
BASELINE_MIN_RUNS = 1


@dataclass(frozen=True)
class BaselineForecast:
    status: str
    reason: str | None
    raw_values: dict[str, float]  # keyed by outcome name; empty when unavailable
    run_count: int


def baseline_forecast(history: Sequence[HistorySummary]) -> BaselineForecast:
    m = len(history)
    if m < BASELINE_MIN_RUNS:
        return BaselineForecast(
            status=UNAVAILABLE,
            reason="no eligible runs in the history window",
            raw_values={},
            run_count=0,
        )
    sums = [0.0] * len(OUTCOME_NAMES)
    for h in history:
        for i, v in enumerate(outcome_vector(h)):
            sums[i] += float(v)
    return BaselineForecast(
        status=AVAILABLE,
        reason=None,
        raw_values={name: sums[i] / m for i, name in enumerate(OUTCOME_NAMES)},
        run_count=m,
    )
