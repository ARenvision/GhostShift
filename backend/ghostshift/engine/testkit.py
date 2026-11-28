"""Test_Configuration builder (Requirement 9.15, 29.1; DDR-10).

Tests only. Production code builds a Realization through ``draw_realization``.
Modules under ``ghostshift.api`` and ``ghostshift.services`` must not import this one.

``build_fixture`` skips the production range checks (zero defects, out-of-range
durations, long stops, large line intervals) and keeps the structural checks.
"""

from __future__ import annotations

from ghostshift.engine.config import (
    SLOWDOWN_KIND,
    DefectSpec,
    InterruptionSpec,
    Realization,
    ScenarioSpec,
    slowdown_work_ticks,
)


def _check_int(value: object, label: str) -> None:
    if type(value) is not int:
        raise ValueError(f"{label} must be an int, got {value!r}")


def build_fixture(
    spec: ScenarioSpec,
    defects: list[DefectSpec],
    interruptions: list[InterruptionSpec],
) -> tuple[ScenarioSpec, Realization]:
    """Build an in-memory (ScenarioSpec, Realization) pair; raises ValueError if malformed."""
    seen_ids: set[int] = set()
    for defect in defects:
        _check_int(defect.package_id, "defect package_id")
        _check_int(defect.duration_ticks, "defect duration_ticks")
        if not 1 <= defect.package_id <= spec.package_count:
            raise ValueError(
                f"defect package_id {defect.package_id} outside 1..{spec.package_count}"
            )
        if defect.package_id in seen_ids:
            raise ValueError(f"duplicate defect package_id {defect.package_id}")
        seen_ids.add(defect.package_id)
        if defect.duration_ticks < 1:
            raise ValueError("defect duration_ticks must be positive")

    previous_event_id = 0
    previous_checkpoint = 0
    for item in interruptions:
        _check_int(item.event_id, "interruption event_id")
        _check_int(item.checkpoint_package, "interruption checkpoint_package")
        _check_int(item.duration_ticks, "interruption duration_ticks")
        if item.event_id <= previous_event_id:
            raise ValueError("interruption event IDs must be unique and ascending")
        if item.checkpoint_package <= previous_checkpoint:
            raise ValueError(
                "interruption checkpoint packages must be ascending, one per checkpoint"
            )
        if not 1 <= item.checkpoint_package <= spec.package_count:
            raise ValueError(
                f"checkpoint package {item.checkpoint_package} outside 1..{spec.package_count}"
            )
        if item.duration_ticks < 1:
            raise ValueError("interruption duration_ticks must be positive")
        if item.kind == SLOWDOWN_KIND:
            slowdown_work_ticks(item.duration_ticks, spec.slowdown_speed)
        previous_event_id = item.event_id
        previous_checkpoint = item.checkpoint_package

    realization = Realization(
        defects=tuple(sorted(defects, key=lambda d: d.package_id)),
        interruptions=tuple(interruptions),
    )
    return spec, realization
