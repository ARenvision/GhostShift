"""Forecaster inputs and features (Requirement 13, design "Inputs and features").

The Forecaster only sees ``HistorySummary`` values built from completed,
comparable runs. No Root_Seed, event data, or future run is a field here
(forecast-isolation steering).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

import numpy as np

from ghostshift.engine.units import ticks_to_minutes_float

OUTCOME_NAMES = ("n", "E", "F", "S", "C")
INPUT_NAMES = ("n", "E", "F+S")


@dataclass(frozen=True)
class HistorySummary:
    """One completed comparable run, in forecast units (minutes)."""

    n: int  # Affected_Package count
    E: float  # correction effort, minutes
    F: float  # full-stop minutes
    S: float  # Equivalent_Slowdown_Loss minutes
    C: float  # complete-run finish minutes
    category_totals: tuple[tuple[str, int], ...] = ()


def _category_totals(raw: Any) -> tuple[tuple[str, int], ...]:
    if raw is None or raw == "":
        return ()
    data = json.loads(raw) if isinstance(raw, (str, bytes)) else raw
    return tuple(sorted((str(k), int(v)) for k, v in dict(data).items()))


def from_summary_row(row: Mapping[str, Any]) -> HistorySummary:
    """Convert a run_summary row (ticks) into a HistorySummary (minutes)."""
    return HistorySummary(
        n=int(row["defect_count"]),
        E=ticks_to_minutes_float(int(row["correction_work_ticks"])),
        F=ticks_to_minutes_float(int(row["full_stop_ticks"])),
        S=ticks_to_minutes_float(int(row["slowdown_loss_ticks"])),
        C=ticks_to_minutes_float(int(row["t_finish_ticks"])),
        category_totals=_category_totals(row.get("category_totals_json")),
    )


def outcome_vector(h: HistorySummary) -> np.ndarray:
    return np.array([h.n, h.E, h.F, h.S, h.C], dtype=float)


def input_vector(h: HistorySummary) -> np.ndarray:
    return np.array([h.n, h.E, h.F + h.S], dtype=float)


def training_pairs(history: Sequence[HistorySummary]) -> tuple[np.ndarray, np.ndarray]:
    """m runs (oldest first) give m - 1 pairs: X_i = input(i), Y_i = outcome(i + 1)."""
    m = len(history)
    count = max(m - 1, 0)
    X = np.empty((count, len(INPUT_NAMES)), dtype=float)
    Y = np.empty((count, len(OUTCOME_NAMES)), dtype=float)
    for i in range(count):
        X[i] = input_vector(history[i])
        Y[i] = outcome_vector(history[i + 1])
    return X, Y


def forecast_input(history: Sequence[HistorySummary]) -> np.ndarray:
    """Input vector of the most recent run."""
    if not history:
        raise ValueError("history is empty")
    return input_vector(history[-1])
