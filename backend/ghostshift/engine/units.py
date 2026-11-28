"""Time units and conversions (Requirement 26, DDR-8).

All times, durations, and work amounts are integer ticks. This is the only
module that converts between ticks and seconds, minutes, or employee-hours.
Labor figures are "modeled assigned employee-hours", not measured or payroll hours.
"""

from __future__ import annotations

from fractions import Fraction

TICKS_PER_SECOND = 10
TICKS_PER_MINUTE = 600
TICKS_PER_HOUR = 36_000
SHIFT_TICKS = 288_000
SHIFT_SECONDS = 28_800
# PD-2: ideal line duration of 400 minutes (approved operating default).
IDEAL_LINE_TICKS = 240_000


def ticks_to_seconds(t: int) -> Fraction:
    """Exact seconds for a tick count."""
    return Fraction(t, TICKS_PER_SECOND)


def ticks_to_minutes(t: int) -> Fraction:
    """Exact minutes for a tick count."""
    return Fraction(t, TICKS_PER_MINUTE)


def ticks_to_employee_hours(t: int) -> Fraction:
    """Exact modeled assigned employee-hours for employee-ticks."""
    return Fraction(t, TICKS_PER_HOUR)


def _to_int_ticks(value: int | Fraction, factor: int, what: str) -> int:
    ticks = Fraction(value) * factor
    if ticks.denominator != 1:
        raise ValueError(f"{what} {value!r} does not convert to a whole number of ticks")
    return int(ticks)


def seconds_to_ticks(s: int | Fraction) -> int:
    """Ticks for a number of seconds; raises ValueError if not integral."""
    return _to_int_ticks(s, TICKS_PER_SECOND, "seconds")


def minutes_to_ticks(m: int | Fraction) -> int:
    """Ticks for a number of minutes; raises ValueError if not integral."""
    return _to_int_ticks(m, TICKS_PER_MINUTE, "minutes")


def ticks_to_minutes_float(t: int) -> float:
    """The only float boundary (used for HistorySummary)."""
    return float(ticks_to_minutes(t))
