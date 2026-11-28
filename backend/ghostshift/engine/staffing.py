"""Staffing analysis (Requirements 9 and 29.2; design "Staffing analysis").

All values are integer ticks or exact Fractions. The search reuses the original
arrivals and durations from the timeline; nothing is redrawn. Labor figures are
"modeled assigned employee-hours". The capacity reference is not the staffing
result.
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction

from ghostshift.engine import units
from ghostshift.engine.config import ScenarioSpec
from ghostshift.engine.metrics import (
    EMPTY_UTILIZATION_LABEL,
    LABOR_LABEL,
    safe_ratio,
)
from ghostshift.engine.simulate import Timeline

CONSTRAINT_LINE_OVERRUN = "line_overrun"
CONSTRAINT_LATE_ARRIVAL = "late_arrival"
CAPACITY_REFERENCE_LABEL = "capacity reference, not the staffing result"
CONSTRAINT_REASON = "added correction workers cannot resolve this constraint"


@dataclass(frozen=True)
class Assignment:
    package_id: int
    worker: int
    arrival: int
    start: int
    finish: int


@dataclass(frozen=True)
class LatePackage:
    package_id: int
    arrival: int
    duration: int
    finish_at_earliest: int  # arrival + duration


@dataclass(frozen=True)
class StaffingResult:
    constraint: str | None  # None, "line_overrun", or "late_arrival"
    r_min: int | None  # None under a constraint
    additional_employees: int | None  # PD-4: r_min - 1
    total_workforce: int | None  # PD-1: line_operators + r_min
    reason: str | None
    t_line: int
    t_finish: int | None  # T_finish(r_min); None under a constraint
    completes_within_shift: bool | None
    late_packages: tuple[LatePackage, ...]
    first_late_package: LatePackage | None
    n_defects: int
    correction_load_ticks: int  # L
    capacity_reference: int  # ceil(L / SHIFT_TICKS); 0 when L == 0
    capacity_reference_label: str
    labor_label: str
    line_labor_hours: Fraction | None
    correction_labor_hours: Fraction | None
    total_labor_hours: Fraction | None
    correction_utilization: Fraction | None
    correction_utilization_num: Fraction | None
    correction_utilization_den: Fraction | None
    empty_schedule: bool
    utilization_label: str | None


def correction_schedule(
    arrivals: list[int] | tuple[int, ...],
    durations: list[int] | tuple[int, ...],
    r: int,
) -> list[Assignment]:
    """FIFO correction schedule over r workers.

    Packages are served in arrival order (ties by package ID, which is the input
    index + 1). Each goes to the lowest-ID idle worker, or to the worker that
    frees first (lowest ID on ties) when none is idle. start = max(arrival, free).
    """
    if r < 1:
        raise ValueError("r must be at least 1")
    if len(arrivals) != len(durations):
        raise ValueError("arrivals and durations must have the same length")
    order = sorted(range(len(arrivals)), key=lambda i: (arrivals[i], i))
    free = [0] * r
    out: list[Assignment] = []
    for i in order:
        arrival = arrivals[i]
        idle = [w for w in range(r) if free[w] <= arrival]
        if idle:
            w = idle[0]
        else:
            w = min(range(r), key=lambda x: (free[x], x))
        start = max(arrival, free[w])
        finish = start + durations[i]
        free[w] = finish
        out.append(Assignment(i + 1, w + 1, arrival, start, finish))
    return out


def _t_finish(t_line: int, assignments: list[Assignment]) -> int:
    return max(t_line, max((a.finish for a in assignments), default=0))


def staffing_analysis(tl: Timeline, spec: ScenarioSpec) -> StaffingResult:
    """Smallest correction-worker count finishing within the shift [PD-1, PD-4]."""
    shift = units.SHIFT_TICKS
    affected = [p for p in tl.packages if p.affected]
    arrivals = [p.release_tick for p in affected]
    durations = [p.duration_ticks or 0 for p in affected]
    ids = [p.package_id for p in affected]
    n_defects = len(affected)
    load = sum(durations)
    capacity = -(-load // shift)

    def constrained(name: str, late: tuple[LatePackage, ...]) -> StaffingResult:
        return StaffingResult(
            constraint=name,
            r_min=None,
            additional_employees=None,
            total_workforce=None,
            reason=CONSTRAINT_REASON,
            t_line=tl.t_line,
            t_finish=None,
            completes_within_shift=None,
            late_packages=late,
            first_late_package=late[0] if late else None,
            n_defects=n_defects,
            correction_load_ticks=load,
            capacity_reference=capacity,
            capacity_reference_label=CAPACITY_REFERENCE_LABEL,
            labor_label=LABOR_LABEL,
            line_labor_hours=None,
            correction_labor_hours=None,
            total_labor_hours=None,
            correction_utilization=None,
            correction_utilization_num=None,
            correction_utilization_den=None,
            empty_schedule=load == 0,
            utilization_label=EMPTY_UTILIZATION_LABEL if load == 0 else None,
        )

    # 1. Line overrun.
    if tl.t_line > shift:
        return constrained(CONSTRAINT_LINE_OVERRUN, ())

    # 2. Late arrival (equality is on time).
    late = tuple(
        LatePackage(pid, a, d, a + d)
        for pid, a, d in zip(ids, arrivals, durations)
        if a + d > shift
    )
    if late:
        return constrained(CONSTRAINT_LATE_ARRIVAL, late)

    # 3. Linear search; range(1, max(n, 1) + 1) is never empty (Requirement 29.2).
    found_r = None
    found_finish = 0
    for r in range(1, max(n_defects, 1) + 1):
        finish = _t_finish(tl.t_line, correction_schedule(arrivals, durations, r))
        if finish <= shift:
            found_r = r
            found_finish = finish
            break
    if found_r is None:
        # Unreachable when no package is late (r = n_defects starts each at arrival).
        raise AssertionError("no feasible staff count despite no constraint")

    assigned_correction = found_r * found_finish
    util = safe_ratio(load, assigned_correction)
    line_hours = units.ticks_to_employee_hours(spec.line_operators * tl.t_line)
    corr_hours = units.ticks_to_employee_hours(assigned_correction)
    empty = util.empty_schedule or load == 0
    return StaffingResult(
        constraint=None,
        r_min=found_r,
        additional_employees=found_r - 1,
        total_workforce=spec.line_operators + found_r,
        reason=None,
        t_line=tl.t_line,
        t_finish=found_finish,
        completes_within_shift=True,
        late_packages=(),
        first_late_package=None,
        n_defects=n_defects,
        correction_load_ticks=load,
        capacity_reference=capacity,
        capacity_reference_label=CAPACITY_REFERENCE_LABEL,
        labor_label=LABOR_LABEL,
        line_labor_hours=line_hours,
        correction_labor_hours=corr_hours,
        total_labor_hours=line_hours + corr_hours,
        correction_utilization=util.value,
        correction_utilization_num=util.numerator,
        correction_utilization_den=util.denominator,
        empty_schedule=empty,
        utilization_label=EMPTY_UTILIZATION_LABEL if empty else None,
    )
