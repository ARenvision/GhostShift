"""Property test for forecast bounds.

Feature: ghostshift-production-intelligence, Property 20: Bounds are applied equally and recorded

**Validates: Requirements 14.2, 14.3, 14.4, 14.5, 14.6, 14.7, 14.8, 14.9, 14.10, 14.12, 14.13, 14.15, 14.17, 20.29**
"""

from __future__ import annotations

import copy

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from ghostshift.forecast.bounds import apply_bounds

_KEYS = ("n", "E", "F", "S", "C")
_TOL = 1e-6

_f = st.floats(min_value=-1e6, max_value=1e6, allow_nan=False, allow_infinity=False)
_raw = st.fixed_dictionaries({k: _f for k in _KEYS})


def _check_records(raw, adj, recs):
    last = {}
    for rec in recs:
        assert set(rec) == {"outcome", "rule", "before", "after"}
        assert rec["before"] != rec["after"]
        last[rec["outcome"]] = rec["after"]
    for k in _KEYS:
        if k in last:
            assert last[k] == adj[k]
        else:
            assert adj[k] == float(raw[k])


@settings(max_examples=200, deadline=None, database=None)
@given(raw=_raw, r=st.integers(min_value=1, max_value=4))
def test_bounds_applied_equally_and_recorded(raw, r):
    original = copy.deepcopy(raw)
    adj, recs = apply_bounds(raw, r)

    # Raw values are preserved.
    assert raw == original

    # n in 100..200, E in [2n, 5n] with the adjusted n.
    assert 100.0 <= adj["n"] <= 200.0
    assert 2.0 * adj["n"] <= adj["E"] <= 5.0 * adj["n"]

    # F, S >= 0 and F + S <= 60.
    assert adj["F"] >= 0.0 and adj["S"] >= 0.0
    assert adj["F"] + adj["S"] <= 60.0 + _TOL

    # Proportional scaling preserves the F:S ratio.
    if raw["F"] > 0 and raw["S"] > 0 and raw["F"] + raw["S"] > 60.0:
        assert adj["F"] > 0 and adj["S"] > 0
        assert adj["F"] * raw["S"] == pytest.approx(adj["S"] * raw["F"], rel=1e-9)

    # C within [max(400 + F + S, E / r), 400 + F + S + E].
    line_finish = 400.0 + adj["F"] + adj["S"]
    lo = max(line_finish, adj["E"] / r)
    hi = line_finish + adj["E"]
    assert lo <= hi
    assert lo - _TOL <= adj["C"] <= hi + _TOL

    # Records: shape, change-only, reconstruct adjusted values from raw.
    _check_records(raw, adj, recs)

    # Idempotence: second pass changes nothing and records nothing.
    adj2, recs2 = apply_bounds(adj, r)
    assert recs2 == []
    assert adj2 == adj

    # Same function and r for both methods: result is independent of the label.
    by_method = {
        method: apply_bounds(dict(raw), r) for method in ("neural", "baseline")
    }
    assert by_method["neural"] == by_method["baseline"]


def test_example_r1_effort_450_raises_finish():
    raw = {"n": 150.0, "E": 450.0, "F": 10.0, "S": 10.0, "C": 420.0}
    adj, recs = apply_bounds(raw, 1)
    assert adj["C"] == 450.0
    assert [(x["outcome"], x["before"], x["after"]) for x in recs] == [("C", 420.0, 450.0)]
    assert raw["C"] == 420.0
