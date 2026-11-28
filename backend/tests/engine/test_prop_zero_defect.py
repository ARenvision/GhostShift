# Feature: ghostshift-production-intelligence, Property 32: Zero-defect and empty-schedule safety
"""Property 32 (task 8.4): zero-defect, interruption-free fixtures never divide by zero
or take min()/max() of an empty sequence.

**Validates: Requirements 29.1, 29.2, 29.3, 29.4, 20.31**
"""

from __future__ import annotations

from fractions import Fraction

from hypothesis import given, settings
from hypothesis import strategies as st

from ghostshift.engine import units
from ghostshift.engine.config import ScenarioSpec
from ghostshift.engine.metrics import EMPTY_UTILIZATION_LABEL, metrics
from ghostshift.engine.simulate import simulate
from ghostshift.engine.snapshot import snapshot
from ghostshift.engine.staffing import CONSTRAINT_LINE_OVERRUN, staffing_analysis
from ghostshift.engine.testkit import build_fixture


def _safe(fn, *args):
    try:
        return fn(*args)
    except ZeroDivisionError as exc:  # pragma: no cover - failure path
        raise AssertionError(f"ZeroDivisionError in {fn.__name__}: {exc}") from exc
    except ValueError as exc:  # pragma: no cover - failure path
        raise AssertionError(f"ValueError (empty min/max?) in {fn.__name__}: {exc}") from exc


@settings(max_examples=100, deadline=None, database=None)
@given(
    r=st.integers(1, 5),
    interval=st.integers(1, 60),
    n=st.one_of(st.integers(1, 5000), st.sampled_from([1, 4800, 4801, 5000])),
)
def test_property_32_zero_defect_safety(r, interval, n):
    spec = ScenarioSpec(package_count=n, line_interval_ticks=interval)
    spec, real = build_fixture(spec, [], [])
    tl = _safe(simulate, spec, real, r)
    m = _safe(metrics, tl, spec)

    assert tl.t_finish == tl.t_line
    assert m.t_finish == m.t_line == tl.t_line
    assert m.correction_load_ticks == 0 and tl.correction_load == 0
    assert m.correction_effort_hours == 0
    assert m.correction_utilization == 0
    assert m.empty_schedule is True
    assert m.utilization_label == EMPTY_UTILIZATION_LABEL == "no corrections scheduled"
    assert m.idle_hours == units.ticks_to_employee_hours(r * tl.t_finish)
    assert m.idle_hours == Fraction(r * tl.t_finish, 36_000)
    assert m.queue_peak == 0

    sr = _safe(staffing_analysis, tl, spec)
    assert sr.correction_load_ticks == 0
    assert sr.capacity_reference == 0
    assert sr.n_defects == 0
    if tl.t_line <= units.SHIFT_TICKS:
        assert sr.constraint is None
        assert sr.r_min == 1
        assert sr.additional_employees == 0
        assert sr.empty_schedule is True
        assert sr.correction_utilization == 0
        assert sr.utilization_label == EMPTY_UTILIZATION_LABEL
    else:
        assert sr.constraint == CONSTRAINT_LINE_OVERRUN
        assert sr.r_min is None

    for t in (0, tl.t_line, tl.t_finish):
        s = _safe(snapshot, tl, t)
        assert s.awaiting + s.accepted + s.queued + s.in_service == n
        assert s.queued == 0 and s.in_service == 0
        assert s.queue_length == 0 and s.queue == () and s.workers == ()
        assert s.corrections_completed == 0
        assert s.defects_detected == 0
        assert s.awaiting == n - s.processed
        assert s.accepted == s.processed
    end = snapshot(tl, tl.t_finish)
    assert end.accepted == n and end.awaiting == 0
    assert snapshot(tl, tl.t_line).accepted == n
