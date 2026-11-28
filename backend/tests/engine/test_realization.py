"""Deterministic examples for engine.realization (Requirements 2, 5, 6; DDR-3)."""

from __future__ import annotations

from ghostshift.engine import units
from ghostshift.engine.config import (
    CHECKPOINT_PACKAGES,
    DEFECT_TICK_RANGE,
    INTERRUPTION_TICK_RANGES,
)
from ghostshift.engine.realization import (
    draw_realization,
    realization_hash,
    rng_details,
)

SEEDS = (0, 1, 42, 2**100 + 7)


def test_same_seed_same_realization_and_hash() -> None:
    for seed in SEEDS:
        a, b = draw_realization(seed), draw_realization(seed)
        assert a == b
        assert realization_hash(a) == realization_hash(b)


def test_different_seeds_differ() -> None:
    hashes = {realization_hash(draw_realization(s)) for s in SEEDS}
    assert len(hashes) == len(SEEDS)


def test_defect_ranges() -> None:
    lo, hi = DEFECT_TICK_RANGE
    for seed in SEEDS:
        real = draw_realization(seed)
        ids = [d.package_id for d in real.defects]
        assert 100 <= len(ids) <= 200
        assert ids == sorted(set(ids))
        assert 1 <= ids[0] and ids[-1] <= 5000
        for d in real.defects:
            assert 1 <= d.category <= 8
            assert lo <= d.duration_ticks <= hi
            assert d.duration_ticks % units.TICKS_PER_SECOND == 0


def test_interruptions_ascending_ids_and_ranges() -> None:
    saw_any = False
    for seed in range(40):
        real = draw_realization(seed)
        events = real.interruptions
        assert [e.event_id for e in events] == list(range(1, len(events) + 1))
        cps = [e.checkpoint_package for e in events]
        assert cps == sorted(set(cps))
        assert set(cps) <= set(CHECKPOINT_PACKAGES)
        for e in events:
            lo, hi = INTERRUPTION_TICK_RANGES[e.kind]
            assert lo <= e.duration_ticks <= hi
            assert e.duration_ticks % units.TICKS_PER_SECOND == 0
        saw_any = saw_any or bool(events)
    assert saw_any


def test_values_are_python_ints() -> None:
    real = draw_realization(5)
    for d in real.defects:
        assert type(d.package_id) is int and type(d.category) is int
        assert type(d.duration_ticks) is int
    for e in real.interruptions:
        assert type(e.event_id) is int and type(e.duration_ticks) is int


def test_hash_is_sha256_hex_and_rng_details() -> None:
    h = realization_hash(draw_realization(1))
    assert len(h) == 64 and int(h, 16) >= 0
    d = rng_details()
    assert d["bit_generator"] == "PCG64"
    assert d["spawn_order"] == ["defects", "categories", "durations", "equipment"]
    for key in ("numpy_version", "python_version", "platform"):
        assert d[key]
