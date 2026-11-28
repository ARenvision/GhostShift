"""Property 2: Realization ranges and category accounting.

**Validates: Requirements 1.4, 1.5, 1.6, 2.2, 2.3, 2.4, 2.6, 2.7, 3.9, 20.3, 20.4**
"""

from __future__ import annotations

from collections import Counter

from hypothesis import given, settings, strategies as st

from ghostshift.engine import units
from ghostshift.engine.realization import draw_realization

SEEDS = st.integers(0, 2**128 - 1)


# Feature: ghostshift-production-intelligence, Property 2: Realization ranges and category accounting
@settings(max_examples=200, deadline=None, database=None)
@given(seed=SEEDS)
def test_realization_ranges_and_category_accounting(seed: int) -> None:
    real = draw_realization(seed)
    defects = real.defects

    # Defect count 100..200.
    n = len(defects)
    assert 100 <= n <= 200

    # Distinct, sorted package IDs within 1..5000.
    ids = [d.package_id for d in defects]
    assert ids == sorted(ids)
    assert len(set(ids)) == n
    assert all(1 <= i <= 5000 for i in ids)

    # Exactly one category per defect, 1..8; totals sum to defect count.
    assert all(isinstance(d.category, int) and 1 <= d.category <= 8 for d in defects)
    totals = Counter(d.category for d in defects)
    assert set(totals) <= set(range(1, 9))
    assert sum(totals.values()) == n

    # Duration stored on every defect record: 1,200..3,000 ticks, whole seconds.
    for d in defects:
        assert 1200 <= d.duration_ticks <= 3000
        seconds = units.ticks_to_seconds(d.duration_ticks)
        assert seconds == int(seconds)
        assert units.seconds_to_ticks(int(seconds)) == d.duration_ticks
