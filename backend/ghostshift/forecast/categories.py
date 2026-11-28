"""Category forecast (Requirement 14.14).

share_c = window sum of category c / window sum over all categories;
forecast_c = adjusted_n * share_c. Values stay fractional (14.15); only the
display rounds.

Zero-total window: shares come out EQUAL (1/8 each), so forecasts still sum to
adjusted_n and nothing divides by zero.
"""

from __future__ import annotations

from typing import Mapping, Sequence

from ghostshift.forecast.features import HistorySummary

CATEGORY_KEYS = tuple(str(c) for c in range(1, 9))


def category_shares(history: Sequence[HistorySummary]) -> dict[str, float]:
    sums = {k: 0 for k in CATEGORY_KEYS}
    for h in history:
        for k, v in h.category_totals:
            sums[str(k)] = sums.get(str(k), 0) + int(v)
    total = sum(sums.values())
    if total <= 0:
        equal = 1.0 / len(CATEGORY_KEYS)
        return {k: equal for k in CATEGORY_KEYS}
    return {k: sums[k] / total for k in CATEGORY_KEYS}


def category_forecast(adjusted_n: float, shares: Mapping[str, float]) -> dict[str, float]:
    return {k: adjusted_n * s for k, s in shares.items()}
