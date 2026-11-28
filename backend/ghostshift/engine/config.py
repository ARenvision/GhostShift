"""Scenario and Realization types (Requirements 1, 3, 6; DDR-3).

All times are integer ticks. Conversions go through ``ghostshift.engine.units``.
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from typing import Literal

from ghostshift.engine import units

InterruptionKind = Literal[
    "conveyor_jam", "scanner_outage", "equipment_stoppage", "production_slowdown"
]

# Requirement 3.1-3.8: Error_Category 1..8 in order.
ERROR_CATEGORIES: dict[int, str] = {
    1: "Incorrect shipping label",
    2: "Missing shipping label",
    3: "Damaged packaging",
    4: "Incorrect package weight",
    5: "Barcode scanning failure",
    6: "Incorrect package contents",
    7: "Packaging seal failure",
    8: "Sorting or routing error",
}
CATEGORY_COUNT = len(ERROR_CATEGORIES)

# Requirement 6: inclusive duration ranges in whole seconds.
INTERRUPTION_SECONDS_RANGES: dict[str, tuple[int, int]] = {
    "conveyor_jam": (300, 720),
    "scanner_outage": (180, 480),
    "equipment_stoppage": (480, 900),
    "production_slowdown": (600, 1200),
}
INTERRUPTION_KINDS: tuple[str, ...] = tuple(INTERRUPTION_SECONDS_RANGES)

# The same ranges in ticks (inclusive).
INTERRUPTION_TICK_RANGES: dict[str, tuple[int, int]] = {
    kind: (units.seconds_to_ticks(lo), units.seconds_to_ticks(hi))
    for kind, (lo, hi) in INTERRUPTION_SECONDS_RANGES.items()
}

# Defect (correction) duration range in whole seconds: 120..300 s -> 1200..3000 ticks.
DEFECT_SECONDS_RANGE: tuple[int, int] = (120, 300)
DEFECT_TICK_RANGE: tuple[int, int] = (
    units.seconds_to_ticks(DEFECT_SECONDS_RANGE[0]),
    units.seconds_to_ticks(DEFECT_SECONDS_RANGE[1]),
)

# Affected_Package count range (Requirement 3).
AFFECTED_COUNT_RANGE: tuple[int, int] = (100, 200)
CHECKPOINT_PACKAGES: tuple[int, ...] = (1000, 2000, 3000, 4000)

SLOWDOWN_KIND = "production_slowdown"
STOP_KINDS: tuple[str, ...] = ("conveyor_jam", "scanner_outage", "equipment_stoppage")


def slowdown_work_ticks(duration_ticks: int, speed: Fraction) -> int:
    """Line work delivered during a slowdown; raises ValueError if not an integer."""
    num = duration_ticks * speed.numerator
    if num % speed.denominator != 0:
        raise ValueError(
            f"slowdown of {duration_ticks} ticks at speed {speed} gives non-integer work"
        )
    return num // speed.denominator


@dataclass(frozen=True)
class ScenarioSpec:
    package_count: int = 5000
    line_interval_ticks: int = 48  # PD-2 (IDEAL_LINE_TICKS // package_count)
    line_operators: int = 2  # PD-1
    correction_workers: int = 1  # PD-1
    shift_ticks: int = units.SHIFT_TICKS
    slowdown_speed: Fraction = Fraction(1, 2)

    def __post_init__(self) -> None:
        if self.package_count < 1 or self.line_interval_ticks < 1:
            raise ValueError("package_count and line_interval_ticks must be positive")
        if self.line_operators < 1 or self.correction_workers < 1:
            raise ValueError("worker counts must be at least 1")
        if not (0 < self.slowdown_speed < 1):
            raise ValueError("slowdown_speed must be between 0 and 1 exclusive")
        # Slowdown work must stay integer for every allowed whole-second duration.
        lo, hi = INTERRUPTION_SECONDS_RANGES[SLOWDOWN_KIND]
        for seconds in (lo, hi):
            slowdown_work_ticks(units.seconds_to_ticks(seconds), self.slowdown_speed)
        if units.seconds_to_ticks(1) * self.slowdown_speed.numerator % self.slowdown_speed.denominator:
            raise ValueError("slowdown work is not integer for whole-second durations")


NORMAL_SCENARIO = ScenarioSpec()


@dataclass(frozen=True)
class InterruptionSpec:
    event_id: int  # 1..k in ascending checkpoint order
    checkpoint_package: int  # 1000, 2000, 3000, 4000
    kind: InterruptionKind
    duration_ticks: int  # seconds_to_ticks(sampled whole seconds)

    def __post_init__(self) -> None:
        if self.kind not in INTERRUPTION_SECONDS_RANGES:
            raise ValueError(f"unknown interruption kind {self.kind!r}")
        if self.duration_ticks < 1:
            raise ValueError("duration_ticks must be positive")
        if self.kind == SLOWDOWN_KIND:
            slowdown_work_ticks(self.duration_ticks, NORMAL_SCENARIO.slowdown_speed)


@dataclass(frozen=True)
class DefectSpec:
    package_id: int
    category: int  # 1..8
    duration_ticks: int  # 1200..3000 in production

    def __post_init__(self) -> None:
        if self.category not in ERROR_CATEGORIES:
            raise ValueError(f"category {self.category!r} not in 1..{CATEGORY_COUNT}")
        if self.duration_ticks < 1:
            raise ValueError("duration_ticks must be positive")


@dataclass(frozen=True)
class Realization:
    """The Event_Realization."""

    defects: tuple[DefectSpec, ...]  # sorted by package_id
    interruptions: tuple[InterruptionSpec, ...]
