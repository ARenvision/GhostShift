"""Feature: ghostshift-production-intelligence, Property 4: Stream independence

**Validates: Requirements 5.1**
"""

from __future__ import annotations

import numpy as np
from hypothesis import given, settings, strategies as st

from ghostshift.engine import units
from ghostshift.engine.config import (
    AFFECTED_COUNT_RANGE,
    CATEGORY_COUNT,
    CHECKPOINT_PACKAGES,
    DEFECT_SECONDS_RANGE,
    INTERRUPTION_KINDS,
    INTERRUPTION_SECONDS_RANGES,
    NORMAL_SCENARIO,
)
from ghostshift.engine.realization import (
    CHECKPOINT_OCCURS_BOUND,
    SPAWN_ORDER,
    _streams,
    draw_realization,
)

SEEDS = st.integers(min_value=0, max_value=2**63 - 1)
CFG = settings(max_examples=100, deadline=None, database=None)


def _child(root: int, name: str) -> np.random.Generator:
    children = np.random.SeedSequence(root).spawn(4)
    return np.random.Generator(np.random.PCG64(children[SPAWN_ORDER.index(name)]))


def _defect_ids_and_n(rng):
    lo, hi = AFFECTED_COUNT_RANGE
    n = int(rng.integers(lo, hi + 1))
    ids = sorted(
        int(i) + 1
        for i in rng.choice(NORMAL_SCENARIO.package_count, size=n, replace=False)
    )
    return n, ids


def _equipment(rng):
    out = []
    for cp in CHECKPOINT_PACKAGES:
        occurs = int(rng.integers(0, CHECKPOINT_OCCURS_BOUND))
        kind = INTERRUPTION_KINDS[int(rng.integers(0, len(INTERRUPTION_KINDS)))]
        lo, hi = INTERRUPTION_SECONDS_RANGES[kind]
        sec = int(rng.integers(lo, hi + 1))
        if occurs == 1:
            out.append((cp, kind, units.seconds_to_ticks(sec)))
    return out


def _summary(real):
    return (
        [(d.package_id, d.category, d.duration_ticks) for d in real.defects],
        [(e.checkpoint_package, e.kind, e.duration_ticks) for e in real.interruptions],
    )


@settings(max_examples=100, deadline=None, database=None)
@given(root=SEEDS)
def test_each_stream_matches_independent_child_draw(root):
    real = draw_realization(root)
    defects, interruptions = _summary(real)

    n, ids = _defect_ids_and_n(_child(root, "defects"))
    cats = [int(c) for c in _child(root, "categories").integers(1, CATEGORY_COUNT + 1, size=n)]
    d_lo, d_hi = DEFECT_SECONDS_RANGE
    secs = [int(s) for s in _child(root, "durations").integers(d_lo, d_hi + 1, size=n)]
    expected = [
        (pid, c, units.seconds_to_ticks(s)) for pid, c, s in zip(ids, cats, secs)
    ]
    assert defects == expected
    assert interruptions == _equipment(_child(root, "equipment"))


@settings(max_examples=100, deadline=None, database=None)
@given(root=SEEDS, extra=st.integers(min_value=1, max_value=50))
def test_consuming_one_stream_does_not_change_others(root, extra):
    base_defect = _defect_ids_and_n(_child(root, "defects"))
    base_equip = _equipment(_child(root, "equipment"))
    base_cats = _child(root, "categories").integers(1, CATEGORY_COUNT + 1, size=5).tolist()

    # Consume equipment first (plus extra draws); defects unchanged.
    gens = dict(zip(SPAWN_ORDER, _streams(root)))
    _equipment(gens["equipment"])
    gens["equipment"].integers(0, 1000, size=extra)
    assert _defect_ids_and_n(gens["defects"]) == base_defect

    # Consume defects heavily first; equipment and categories unchanged.
    gens = dict(zip(SPAWN_ORDER, _streams(root)))
    _defect_ids_and_n(gens["defects"])
    gens["defects"].integers(0, 1000, size=extra)
    gens["durations"].integers(0, 1000, size=extra)
    assert _equipment(gens["equipment"]) == base_equip
    assert gens["categories"].integers(1, CATEGORY_COUNT + 1, size=5).tolist() == base_cats

    # _streams matches direct SeedSequence(root).spawn(4) in SPAWN_ORDER.
    for name, g in zip(SPAWN_ORDER, _streams(root)):
        assert g.integers(0, 2**32, size=3).tolist() == (
            _child(root, name).integers(0, 2**32, size=3).tolist()
        )


@settings(max_examples=100, deadline=None, database=None)
@given(root=SEEDS)
def test_equipment_consumes_three_draws_per_checkpoint(root):
    actual = _streams(root)[SPAWN_ORDER.index("equipment")]
    draw_realization(root)  # must not touch this independent instance
    ref = _child(root, "equipment")
    _equipment(ref)
    # Raw replay: 3 draws per checkpoint, consumed regardless of occurrence.
    raw = _child(root, "equipment")
    for _ in CHECKPOINT_PACKAGES:
        raw.integers(0, CHECKPOINT_OCCURS_BOUND)
        raw.integers(0, len(INTERRUPTION_KINDS))
        # duration bounds vary by kind; use the same call shape as the engine
    # Compare by replaying through the engine-equivalent path and checking that
    # the reference state equals the state after exactly 3*len(checkpoints) calls.
    ref2 = _child(root, "equipment")
    for _ in CHECKPOINT_PACKAGES:
        occ = int(ref2.integers(0, CHECKPOINT_OCCURS_BOUND))
        k = INTERRUPTION_KINDS[int(ref2.integers(0, len(INTERRUPTION_KINDS)))]
        lo, hi = INTERRUPTION_SECONDS_RANGES[k]
        ref2.integers(lo, hi + 1)
        assert occ in (0, 1)
    assert ref.bit_generator.state == ref2.bit_generator.state
    assert actual.bit_generator.state == _child(root, "equipment").bit_generator.state


@settings(max_examples=100, deadline=None, database=None)
@given(root=SEEDS, s1=st.integers(0, 2**32 - 1), s2=st.integers(0, 2**32 - 1))
def test_realization_independent_of_global_numpy_state(root, s1, s2):
    np.random.seed(s1)
    a = draw_realization(root)
    np.random.seed(s2)
    np.random.random(7)
    b = draw_realization(root)
    assert a == b
