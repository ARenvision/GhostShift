"""Seeded Event_Realization draw (Requirements 2, 5, 6.1, 6.2, 23.9; DDR-3).

Four independent streams are children of ``SeedSequence(root_seed).spawn(4)``,
in the order defects, categories, durations, equipment. The draw order inside
each stream is fixed so consumption never depends on outcomes. The Forecaster
model seed is a separate constant and is not derived from the Root_Seed.
"""

from __future__ import annotations

import hashlib
import json
import platform
import sys
from typing import Any

import numpy as np

from ghostshift.engine import units
from ghostshift.engine.config import (
    AFFECTED_COUNT_RANGE,
    CATEGORY_COUNT,
    CHECKPOINT_PACKAGES,
    DEFECT_SECONDS_RANGE,
    INTERRUPTION_KINDS,
    INTERRUPTION_SECONDS_RANGES,
    NORMAL_SCENARIO,
    DefectSpec,
    InterruptionSpec,
    Realization,
)

SPAWN_ORDER: tuple[str, ...] = ("defects", "categories", "durations", "equipment")
BIT_GENERATOR = "PCG64"

# PD-3: each checkpoint triggers an interruption with probability 1/2.
# The draw is integers(0, CHECKPOINT_OCCURS_BOUND); 1 means "occurs".
CHECKPOINT_OCCURS_BOUND = 2  # PD-3


def _streams(root_seed: int) -> tuple[np.random.Generator, ...]:
    children = np.random.SeedSequence(root_seed).spawn(len(SPAWN_ORDER))
    return tuple(np.random.Generator(np.random.PCG64(c)) for c in children)


def draw_realization(root_seed: int) -> Realization:
    """Draw the Event_Realization for a Root_Seed (production ranges)."""
    rng_defect, rng_cat, rng_dur, rng_equip = _streams(root_seed)
    package_count = NORMAL_SCENARIO.package_count  # PD-1/PD-2 scenario: 5,000 packages

    # 1. defects: n, then sorted package IDs (1-based).
    n_lo, n_hi = AFFECTED_COUNT_RANGE
    n = int(rng_defect.integers(n_lo, n_hi + 1))
    ids = sorted(
        int(i) + 1 for i in rng_defect.choice(package_count, size=n, replace=False)
    )

    # 2. categories 1..8, assigned in ascending package order.
    cats = [int(c) for c in rng_cat.integers(1, CATEGORY_COUNT + 1, size=n)]

    # 3. durations in whole seconds, converted to ticks.
    d_lo, d_hi = DEFECT_SECONDS_RANGE
    secs = [int(s) for s in rng_dur.integers(d_lo, d_hi + 1, size=n)]

    defects = tuple(
        DefectSpec(
            package_id=pid, category=cat, duration_ticks=units.seconds_to_ticks(sec)
        )
        for pid, cat, sec in zip(ids, cats, secs)
    )

    # 4. equipment: three draws per checkpoint, always.
    interruptions: list[InterruptionSpec] = []
    for checkpoint in CHECKPOINT_PACKAGES:
        occurs = int(rng_equip.integers(0, CHECKPOINT_OCCURS_BOUND))
        kind_index = int(rng_equip.integers(0, len(INTERRUPTION_KINDS)))
        kind = INTERRUPTION_KINDS[kind_index]
        lo, hi = INTERRUPTION_SECONDS_RANGES[kind]
        seconds = int(rng_equip.integers(lo, hi + 1))
        if occurs == 1:
            interruptions.append(
                InterruptionSpec(
                    event_id=len(interruptions) + 1,
                    checkpoint_package=checkpoint,
                    kind=kind,  # type: ignore[arg-type]
                    duration_ticks=units.seconds_to_ticks(seconds),
                )
            )
    return Realization(defects=defects, interruptions=tuple(interruptions))


def realization_to_dict(real: Realization) -> dict[str, Any]:
    """Plain-integer, JSON-ready form of a Realization."""
    return {
        "defects": [
            {
                "package_id": d.package_id,
                "category": d.category,
                "duration_ticks": d.duration_ticks,
            }
            for d in real.defects
        ],
        "interruptions": [
            {
                "event_id": e.event_id,
                "checkpoint_package": e.checkpoint_package,
                "kind": e.kind,
                "duration_ticks": e.duration_ticks,
            }
            for e in real.interruptions
        ],
    }


def canonical_json(real: Realization) -> str:
    return json.dumps(
        realization_to_dict(real), sort_keys=True, separators=(",", ":")
    )


def realization_hash(real: Realization) -> str:
    """SHA-256 hex digest of the canonical JSON of the realization."""
    return hashlib.sha256(canonical_json(real).encode("utf-8")).hexdigest()


def rng_details() -> dict[str, Any]:
    """Replay environment record stored as ``rng_details_json`` (DDR-3)."""
    return {
        "bit_generator": BIT_GENERATOR,
        "numpy_version": np.__version__,
        "python_version": sys.version.split()[0],
        "platform": platform.platform(),
        "spawn_order": list(SPAWN_ORDER),
    }
