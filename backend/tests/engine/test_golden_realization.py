"""Golden realization hash and statistical sanity (task 6.7; DDR-3; PD-3).

**Validates: Requirements 5.3, 5.6, 25.2, 2.5, 6.2**
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

from ghostshift.engine.config import (
    CATEGORY_COUNT,
    CHECKPOINT_PACKAGES,
    INTERRUPTION_KINDS,
)
from ghostshift.engine.realization import draw_realization, realization_hash

GOLDEN_SEED = 20261120
FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "golden_realization.sha256"
SANITY_SEEDS = 2000


def _committed_digest() -> str:
    lines = [
        ln.strip()
        for ln in FIXTURE.read_text(encoding="utf-8").splitlines()
        if ln.strip() and not ln.startswith("#")
    ]
    assert len(lines) == 1
    return lines[0]


def test_golden_realization_hash_matches_committed_value() -> None:
    actual = realization_hash(draw_realization(GOLDEN_SEED))
    assert actual == _committed_digest(), (
        "Realization hash changed: replay-from-seed depends on the pinned NumPy "
        "(see DDR-3). Check the NumPy version before updating the fixture."
    )


def test_statistical_sanity_over_deterministic_seeds() -> None:
    categories: Counter[int] = Counter()
    kinds: Counter[str] = Counter()
    checkpoints = 0
    occurrences = 0
    for seed in range(1, SANITY_SEEDS + 1):
        real = draw_realization(seed)
        categories.update(d.category for d in real.defects)
        kinds.update(e.kind for e in real.interruptions)
        checkpoints += len(CHECKPOINT_PACKAGES)
        occurrences += len(real.interruptions)

    total_defects = sum(categories.values())
    for cat in range(1, CATEGORY_COUNT + 1):
        share = categories[cat] / total_defects
        assert abs(share - 1 / CATEGORY_COUNT) < 0.01, (cat, share)

    total_kinds = sum(kinds.values())
    for kind in INTERRUPTION_KINDS:
        share = kinds[kind] / total_kinds
        assert abs(share - 1 / len(INTERRUPTION_KINDS)) < 0.03, (kind, share)

    # PD-3: each checkpoint triggers an interruption with probability 1/2.
    assert abs(occurrences / checkpoints - 0.5) < 0.03
