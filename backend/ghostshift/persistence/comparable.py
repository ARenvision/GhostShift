"""comparable_key builder (task 11.4, Requirements 12.6, 12.7, DDR-16).

The key is a sha256 over volume, line speed, Staffing_Configuration (Line_Operator
and Correction_Worker counts), the sampling distributions, the interruption
configuration, and the engine MAJOR version. A minor or patch engine change keeps
the key; a major change does not.
"""

from __future__ import annotations

import hashlib
import json

from ghostshift.engine import config as cfg
from ghostshift.engine.config import ScenarioSpec


def engine_major(engine_version: str) -> str:
    major = engine_version.strip().split(".")[0]
    if not major:
        raise ValueError("engine_version has no major component")
    return major


def comparable_key_payload(spec: ScenarioSpec, engine_version: str) -> dict:
    return {
        "volume": spec.package_count,
        "line_speed": {
            "line_interval_ticks": spec.line_interval_ticks,
            "slowdown_speed": [spec.slowdown_speed.numerator, spec.slowdown_speed.denominator],
        },
        "staffing": {
            "line_operators": spec.line_operators,
            "correction_workers": spec.correction_workers,
        },
        "distributions": {
            "defect_ticks": list(cfg.DEFECT_TICK_RANGE),
            "affected_count": list(cfg.AFFECTED_COUNT_RANGE),
            "categories": sorted(cfg.ERROR_CATEGORIES),
        },
        "interruptions": {
            "checkpoints": list(cfg.CHECKPOINT_PACKAGES),
            "tick_ranges": {k: list(v) for k, v in sorted(cfg.INTERRUPTION_TICK_RANGES.items())},
        },
        "engine_major": engine_major(engine_version),
    }


def build_comparable_key(spec: ScenarioSpec, engine_version: str) -> str:
    text = json.dumps(
        comparable_key_payload(spec, engine_version), sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
