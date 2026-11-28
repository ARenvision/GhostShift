"""Forecast bounds (Requirement 14, DDR-15, design "Bounds").

One function serves both the Neural_Forecast and the Baseline_Forecast. All
quantities are floats in minutes. Raw values are never mutated; every change
is recorded as ``{outcome, rule, before, after}``.
"""

from __future__ import annotations

import math
from typing import Any, Mapping

from ghostshift.engine import units

# PD-2: predicted line finish = ideal line minutes (400) + F + S.
IDEAL_LINE_MIN: float = float(units.ticks_to_minutes(units.IDEAL_LINE_TICKS))

# PD-3: default interruption configuration bounds F + S to 60 minutes.
MAX_EQUIVALENT_DELAY_MIN: float = 60.0

N_MIN = 100.0
N_MAX = 200.0
E_PER_PACKAGE_MIN = 2.0
E_PER_PACKAGE_MAX = 5.0


def apply_bounds(
    raw: Mapping[str, float], correction_workers: int
) -> tuple[dict[str, float], list[dict[str, Any]]]:
    """Return ``(adjusted, adjustments)`` for raw outcomes ``n, E, F, S, C``."""
    if correction_workers < 1:
        raise ValueError("correction_workers must be at least 1")
    r = float(correction_workers)
    adj: dict[str, float] = {k: float(raw[k]) for k in ("n", "E", "F", "S", "C")}
    records: list[dict[str, Any]] = []

    def change(outcome: str, rule: str, after: float) -> None:
        before = adj[outcome]
        if after != before:
            records.append({"outcome": outcome, "rule": rule, "before": before, "after": after})
            adj[outcome] = after

    # 1. n in [100, 200]
    change("n", "n clipped to [100, 200]", min(max(adj["n"], N_MIN), N_MAX))

    # 2. E in [2n, 5n] using the adjusted n
    e_lo = E_PER_PACKAGE_MIN * adj["n"]
    e_hi = E_PER_PACKAGE_MAX * adj["n"]
    change("E", "E clipped to [2n, 5n]", min(max(adj["E"], e_lo), e_hi))

    # 3. F, S >= 0
    change("F", "F clipped to >= 0", max(adj["F"], 0.0))
    change("S", "S clipped to >= 0", max(adj["S"], 0.0))

    # 4. F + S <= 60 minutes, proportional scaling [PD-3]
    total = adj["F"] + adj["S"]
    if total > MAX_EQUIVALENT_DELAY_MIN:
        factor = MAX_EQUIVALENT_DELAY_MIN / total
        rule = "F + S scaled proportionally to at most 60 minutes"
        new_f = adj["F"] * factor
        new_s = adj["S"] * factor
        # Rounding may leave F + S a few ulps above the bound; step down so
        # the bound holds exactly in floating point (idempotence) [PD-3].
        while new_f + new_s > MAX_EQUIVALENT_DELAY_MIN:
            # Step the larger term: its ulp is the one that can absorb the excess.
            if new_s >= new_f:
                new_s = math.nextafter(new_s, 0.0)
            else:
                new_f = math.nextafter(new_f, 0.0)
        change("F", rule, new_f)
        change("S", rule, new_s)

    # 5. predicted line finish [PD-2]
    line_finish = IDEAL_LINE_MIN + adj["F"] + adj["S"]

    # 6. C within [max(line_finish, E / r), line_finish + E]
    minimum_finish = max(line_finish, adj["E"] / r)
    maximum_finish = line_finish + adj["E"]
    c = adj["C"]
    if c < minimum_finish:
        change("C", "below minimum_finish = max(line finish, E / r)", minimum_finish)
    elif c > maximum_finish:
        change("C", "above maximum_finish = line finish + E", maximum_finish)

    return adj, records
