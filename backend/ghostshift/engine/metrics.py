"""Run metrics (Requirements 8 and 29; DDR-8).

Every value is an exact ``Fraction``. Labor figures are "modeled assigned
employee-hours", not measured or payroll hours. All conversions go through
``ghostshift.engine.units``.
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from typing import Any

from ghostshift.engine import units
from ghostshift.engine.config import SLOWDOWN_KIND, ScenarioSpec
from ghostshift.engine.simulate import (
    EV_CORRECTION_START,
    EV_DEFECT_DETECTED,
    Timeline,
    state_counts_at,
)

LABOR_LABEL = "modeled assigned employee-hours"
EMPTY_UTILIZATION_LABEL = "no corrections scheduled"
_SHIFT_HOURS = Fraction(units.SHIFT_TICKS, units.TICKS_PER_HOUR)


@dataclass(frozen=True)
class SafeRatio:
    value: Fraction
    numerator: Fraction
    denominator: Fraction
    empty_schedule: bool


def safe_ratio(numerator: int | Fraction, denominator: int | Fraction) -> SafeRatio:
    """numerator / denominator; Fraction(0) with empty_schedule=True when the divisor is 0."""
    num = Fraction(numerator)
    den = Fraction(denominator)
    # Callers pass L as the numerator, so a zero numerator means L == 0.
    if den == 0 or num == 0:
        return SafeRatio(Fraction(0), num, den, True)
    return SafeRatio(num / den, num, den, False)


@dataclass(frozen=True)
class RunMetrics:
    correction_load_ticks: int  # L
    correction_effort_hours: Fraction
    line_labor_hours: Fraction
    correction_labor_hours: Fraction
    idle_hours: Fraction
    elapsed_overtime_hours: Fraction
    employee_overtime_hours: Fraction
    accepted_at_shift_end: int
    throughput_per_hour: Fraction
    line_availability: Fraction
    line_availability_num: int
    line_availability_den: int
    schedule_efficiency: Fraction
    schedule_efficiency_num: int
    schedule_efficiency_den: int
    correction_utilization: Fraction
    correction_utilization_num: Fraction
    correction_utilization_den: Fraction
    empty_schedule: bool
    utilization_label: str | None
    queue_peak: int
    full_stop_ticks: int
    slowdown_elapsed_ticks: int
    slowdown_loss_ticks: int
    t_line: int
    t_finish: int

    def to_json(self) -> dict[str, Any]:
        """metrics_json-ready dict: each ratio keeps its numerator and denominator."""

        def frac(f: Fraction) -> dict[str, int]:
            return {"numerator": f.numerator, "denominator": f.denominator}

        def ratio(value: Fraction, num: Fraction | int, den: Fraction | int) -> dict[str, Any]:
            n, d = Fraction(num), Fraction(den)
            return {
                "value": frac(value),
                "numerator": frac(n),
                "denominator": frac(d),
            }

        return {
            "labor_label": LABOR_LABEL,
            "t_line_ticks": self.t_line,
            "t_finish_ticks": self.t_finish,
            "correction_load_ticks": self.correction_load_ticks,
            "correction_effort_hours": frac(self.correction_effort_hours),
            "line_labor_hours": frac(self.line_labor_hours),
            "correction_labor_hours": frac(self.correction_labor_hours),
            "idle_hours": frac(self.idle_hours),
            "elapsed_overtime_hours": frac(self.elapsed_overtime_hours),
            "employee_overtime_hours": frac(self.employee_overtime_hours),
            "accepted_at_shift_end": self.accepted_at_shift_end,
            "throughput_per_hour": ratio(
                self.throughput_per_hour, self.accepted_at_shift_end, _SHIFT_HOURS
            ),
            "line_availability": ratio(
                self.line_availability, self.line_availability_num, self.line_availability_den
            ),
            "schedule_efficiency": ratio(
                self.schedule_efficiency,
                self.schedule_efficiency_num,
                self.schedule_efficiency_den,
            ),
            "correction_utilization": ratio(
                self.correction_utilization,
                self.correction_utilization_num,
                self.correction_utilization_den,
            ),
            "empty_schedule": self.empty_schedule,
            "utilization_label": self.utilization_label,
            "queue_peak": self.queue_peak,
            "full_stop_ticks": self.full_stop_ticks,
            "slowdown_elapsed_ticks": self.slowdown_elapsed_ticks,
            "slowdown_loss_ticks": self.slowdown_loss_ticks,
        }


def queue_peak(tl: Timeline) -> int:
    """Maximum queue length over instants (after all events at each tick)."""
    length = 0
    peak = 0
    events = tl.events
    i = 0
    while i < len(events):
        tick = events[i].tick
        while i < len(events) and events[i].tick == tick:
            if events[i].type == EV_DEFECT_DETECTED:
                length += 1
            elif events[i].type == EV_CORRECTION_START:
                length -= 1
            i += 1
        peak = max(peak, length)
    return peak


def metrics(tl: Timeline, spec: ScenarioSpec) -> RunMetrics:
    """Compute all Requirement 8 measures for a timeline [PD-1, PD-2]."""
    shift = units.SHIFT_TICKS
    r = tl.workers
    load = tl.correction_load
    t_line = tl.t_line
    t_finish = tl.t_finish

    assigned_correction = r * t_finish
    util = safe_ratio(load, assigned_correction)

    full_stop = sum(i.elapsed_ticks for i in tl.interruptions if i.kind != SLOWDOWN_KIND)
    slow_elapsed = sum(i.elapsed_ticks for i in tl.interruptions if i.kind == SLOWDOWN_KIND)
    slow_loss = sum(i.delay_ticks for i in tl.interruptions if i.kind == SLOWDOWN_KIND)

    accepted = state_counts_at(tl, shift)[1]
    employee_overtime = spec.line_operators * max(t_line - shift, 0) + r * max(
        t_finish - shift, 0
    )

    return RunMetrics(
        correction_load_ticks=load,
        correction_effort_hours=units.ticks_to_employee_hours(load),
        line_labor_hours=units.ticks_to_employee_hours(spec.line_operators * t_line),
        correction_labor_hours=units.ticks_to_employee_hours(assigned_correction),
        idle_hours=units.ticks_to_employee_hours(assigned_correction - load),
        elapsed_overtime_hours=units.ticks_to_employee_hours(max(t_finish - shift, 0)),
        employee_overtime_hours=units.ticks_to_employee_hours(employee_overtime),
        accepted_at_shift_end=accepted,
        throughput_per_hour=Fraction(accepted) / _SHIFT_HOURS,
        line_availability=Fraction(t_line - full_stop, t_line),
        line_availability_num=t_line - full_stop,
        line_availability_den=t_line,
        schedule_efficiency=Fraction(units.IDEAL_LINE_TICKS, t_line),
        schedule_efficiency_num=units.IDEAL_LINE_TICKS,
        schedule_efficiency_den=t_line,
        correction_utilization=util.value,
        correction_utilization_num=util.numerator,
        correction_utilization_den=util.denominator,
        empty_schedule=util.empty_schedule or load == 0,
        utilization_label=EMPTY_UTILIZATION_LABEL if (util.empty_schedule or load == 0) else None,
        queue_peak=queue_peak(tl),
        full_stop_ticks=full_stop,
        slowdown_elapsed_ticks=slow_elapsed,
        slowdown_loss_ticks=slow_loss,
        t_line=t_line,
        t_finish=t_finish,
    )
