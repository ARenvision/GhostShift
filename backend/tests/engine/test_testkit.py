"""Tests for engine/testkit.build_fixture (Requirements 9.15, 29.1)."""

from __future__ import annotations

import pytest

from ghostshift.engine.config import (
    NORMAL_SCENARIO,
    DefectSpec,
    InterruptionSpec,
    ScenarioSpec,
)
from ghostshift.engine.testkit import build_fixture


def test_zero_defect_fixture_builds() -> None:
    spec, real = build_fixture(NORMAL_SCENARIO, [], [])
    assert spec == NORMAL_SCENARIO
    assert real.defects == ()
    assert real.interruptions == ()


def test_f10_style_fixture_builds_and_sorts() -> None:
    spec = ScenarioSpec(line_interval_ticks=57)
    defects = [DefectSpec(5000, 1, 3300), DefectSpec(5, 2, 1200)]
    stop = InterruptionSpec(1, 1000, "equipment_stoppage", 108000)  # long stop
    s, real = build_fixture(spec, defects, [stop])
    assert s.line_interval_ticks == 57
    assert [d.package_id for d in real.defects] == [5, 5000]
    assert real.defects[1].duration_ticks == 3300
    assert real.interruptions == (stop,)


def test_duplicate_package_ids_rejected() -> None:
    with pytest.raises(ValueError):
        build_fixture(NORMAL_SCENARIO, [DefectSpec(7, 1, 1200), DefectSpec(7, 2, 1300)], [])


@pytest.mark.parametrize("pid", [0, 5001])
def test_out_of_range_package_id_rejected(pid: int) -> None:
    with pytest.raises(ValueError):
        build_fixture(NORMAL_SCENARIO, [DefectSpec(pid, 1, 1200)], [])


def test_bad_interruption_ordering_rejected() -> None:
    a = InterruptionSpec(1, 2000, "conveyor_jam", 3000)
    b = InterruptionSpec(2, 1000, "scanner_outage", 2000)
    with pytest.raises(ValueError):
        build_fixture(NORMAL_SCENARIO, [], [a, b])
    c = InterruptionSpec(1, 3000, "conveyor_jam", 3000)
    with pytest.raises(ValueError):
        build_fixture(NORMAL_SCENARIO, [], [a, c])
