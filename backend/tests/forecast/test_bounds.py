"""Unit tests for forecast bounds (Requirement 14, DDR-15)."""

from __future__ import annotations

import copy

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from ghostshift.forecast.bounds import apply_bounds


def _raw(**kw):
    # Default C must lie inside the approved range for r=1:
    #   line finish = 400 + F + S = 420
    #   minimum_finish = max(420, E / r) = max(420, 450) = 450
    #   maximum_finish = 420 + E = 870
    # so C = 500 is in [450, 870] and needs no adjustment.
    base = {"n": 150.0, "E": 450.0, "F": 10.0, "S": 10.0, "C": 500.0}
    base.update(kw)
    return base


def _outcomes(adjustments):
    return {a["outcome"] for a in adjustments}


def test_in_range_has_no_adjustments():
    raw = _raw()
    adj, recs = apply_bounds(raw, 1)
    assert adj == raw
    assert recs == []


def test_effort_over_workers_lower_bound_adjusts_finish():
    raw = {"n": 150.0, "E": 450.0, "F": 10.0, "S": 10.0, "C": 420.0}
    # r=1: minimum_finish = max(420, 450 / 1) = 450, so C=420 is raised.
    adj, recs = apply_bounds(raw, 1)
    assert adj["C"] == 450.0
    assert len(recs) == 1
    assert recs[0]["outcome"] == "C"
    assert recs[0]["before"] == 420.0 and recs[0]["after"] == 450.0
    assert "minimum_finish" in recs[0]["rule"]
    assert (adj["n"], adj["E"], adj["F"], adj["S"]) == (150.0, 450.0, 10.0, 10.0)
    # r=2: minimum_finish = max(420, 450 / 2) = max(420, 225) = 420, so C stays.
    adj2, recs2 = apply_bounds(raw, 2)
    assert adj2["C"] == 420.0
    assert recs2 == []


def test_n_clipped_both_sides():
    adj, recs = apply_bounds(_raw(n=50.0, E=300.0), 1)
    assert adj["n"] == 100.0
    assert recs[0]["outcome"] == "n" and recs[0]["before"] == 50.0 and recs[0]["after"] == 100.0
    adj, _ = apply_bounds(_raw(n=500.0, E=900.0), 1)
    assert adj["n"] == 200.0


def test_e_uses_adjusted_n():
    adj, _ = apply_bounds(_raw(n=50.0, E=10.0), 1)
    assert adj["n"] == 100.0
    assert adj["E"] == 200.0
    adj, _ = apply_bounds(_raw(n=150.0, E=5000.0, C=420.0), 1)
    assert adj["E"] == 750.0


def test_f_s_non_negative():
    adj, recs = apply_bounds(_raw(F=-5.0, S=-1.0, C=400.0), 1)
    assert adj["F"] == 0.0 and adj["S"] == 0.0
    assert {"F", "S"} <= _outcomes(recs)


def test_delay_scaling_preserves_ratio():
    adj, recs = apply_bounds(_raw(F=60.0, S=40.0, C=460.0), 1)
    assert adj["F"] + adj["S"] == pytest.approx(60.0)
    assert adj["F"] / adj["S"] == pytest.approx(60.0 / 40.0)
    assert {"F", "S"} <= _outcomes(recs)


def test_line_finish_uses_adjusted_delays():
    adj, _ = apply_bounds(_raw(F=60.0, S=60.0, C=1.0), 1)
    assert adj["C"] == pytest.approx(460.0)


def test_f15_fixture():
    raw = {"n": 150.0, "E": 600.0, "F": 0.0, "S": 0.0, "C": 400.0}
    adj, recs = apply_bounds(raw, 1)
    assert adj["C"] == 600.0
    c_recs = [a for a in recs if a["outcome"] == "C"]
    assert len(c_recs) == 1
    assert c_recs[0]["before"] == 400.0 and c_recs[0]["after"] == 600.0
    assert "minimum_finish" in c_recs[0]["rule"]


def test_two_workers_lower_bound_is_line_finish():
    raw = {"n": 150.0, "E": 600.0, "F": 0.0, "S": 0.0, "C": 400.0}
    adj, recs = apply_bounds(raw, 2)
    assert adj["C"] == 400.0
    assert recs == []


def test_upper_bound_is_line_finish_plus_e():
    raw = {"n": 150.0, "E": 450.0, "F": 10.0, "S": 5.0, "C": 5000.0}
    adj, recs = apply_bounds(raw, 1)
    assert adj["C"] == 400.0 + 15.0 + 450.0
    assert "maximum_finish" in recs[-1]["rule"]


def test_raw_not_mutated():
    raw = _raw(n=10.0, E=1.0, F=-3.0, S=100.0, C=1.0)
    before = copy.deepcopy(raw)
    apply_bounds(raw, 1)
    assert raw == before


def test_invalid_worker_count():
    with pytest.raises(ValueError):
        apply_bounds(_raw(), 0)


_f = st.floats(min_value=-1e4, max_value=1e4, allow_nan=False, allow_infinity=False)


@settings(max_examples=100, deadline=None)
@given(n=_f, E=_f, F=_f, S=_f, C=_f, r=st.integers(min_value=1, max_value=4))
def test_c_within_bounds_for_random_inputs(n, E, F, S, C, r):
    adj, _ = apply_bounds({"n": n, "E": E, "F": F, "S": S, "C": C}, r)
    line_finish = 400.0 + adj["F"] + adj["S"]
    lo = max(line_finish, adj["E"] / r)
    hi = line_finish + adj["E"]
    assert lo <= hi
    assert lo <= adj["C"] <= hi
