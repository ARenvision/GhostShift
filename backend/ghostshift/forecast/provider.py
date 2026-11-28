"""Real ForecastProvider (task 13.6; Requirements 15.1, 15.2, 10.5, 10.6, 10.17, 13.10).

Builds the archive records that ``PlanService`` writes in its single T1
transaction. The Forecaster sees only history summaries (no seeds or events).
"""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from ghostshift.engine.config import ScenarioSpec
from ghostshift.forecast.baseline import baseline_forecast
from ghostshift.forecast.bounds import apply_bounds
from ghostshift.forecast.categories import category_forecast, category_shares
from ghostshift.forecast.features import HistorySummary, from_summary_row
from ghostshift.forecast.neural import library_versions, neural_forecast
from ghostshift.services.plans import ForecastCategory, ForecastPair, ForecastRecord, ForecastValue

# forecast outcome name -> (DB outcome name, unit)
_OUTCOME_MAP = (
    ("n", "defect_count", "count"),
    ("E", "correction_effort_min", "minutes"),
    ("F", "full_stop_min", "minutes"),
    ("S", "slowdown_loss_min", "minutes"),
    ("C", "finish_min", "minutes"),
)


class RealForecastProvider:
    def forecast(
        self, history: Sequence[Mapping[str, Any]], window_length: int, spec: ScenarioSpec
    ) -> ForecastPair:
        summaries = [from_summary_row(row) for row in history]
        run_ids = tuple(str(row["id"]) for row in history)
        versions = library_versions()
        shares = category_shares(summaries) if summaries else {}

        nf = neural_forecast(summaries)
        if nf.status == "available" and nf.raw_prediction is not None:
            neural = self._available(
                "neural", nf.raw_prediction, spec, shares,
                warnings=tuple(nf.warnings),
                model_params=nf.model_params,
                scaling=nf.scaling_json,
                training_run_ids=run_ids,
                library_versions=nf.library_versions,
                training_example_count=nf.training_example_count,
                fallback_identity=nf.fallback_identity,
            )
        else:
            neural = ForecastRecord(
                "neural", "unavailable", nf.reason or "unavailable",
                warnings=tuple(nf.warnings),
                model_params=nf.model_params,
                training_run_ids=run_ids,
                library_versions=nf.library_versions,
                training_example_count=nf.training_example_count,
                fallback_identity=nf.fallback_identity,
            )

        bf = baseline_forecast(summaries)
        if bf.status == "available":
            baseline = self._available(
                "baseline", bf.raw_values, spec, shares,
                warnings=(),
                model_params={"method": "arithmetic_mean", "run_count": bf.run_count},
                scaling=None,
                training_run_ids=run_ids,
                library_versions=versions,
                training_example_count=bf.run_count,
                fallback_identity=None,
            )
        else:
            baseline = ForecastRecord(
                "baseline", "unavailable", bf.reason or "unavailable",
                training_run_ids=run_ids, library_versions=versions,
                training_example_count=0,
            )
        return ForecastPair(neural=neural, baseline=baseline)

    @staticmethod
    def _available(
        method: str,
        raw: Mapping[str, float],
        spec: ScenarioSpec,
        shares: Mapping[str, float],
        **archive: Any,
    ) -> ForecastRecord:
        adjusted, adjustments = apply_bounds(raw, spec.correction_workers)
        values = tuple(
            ForecastValue(
                outcome=db_name,
                raw_value=float(raw[key]),
                adjusted_value=float(adjusted[key]),
                unit=unit,
                adjustments=tuple(a for a in adjustments if a["outcome"] == key),
            )
            for key, db_name, unit in _OUTCOME_MAP
        )
        expected = category_forecast(adjusted["n"], shares)
        categories = tuple(
            ForecastCategory(int(k), float(shares[k]), float(expected[k])) for k in sorted(shares)
        )
        return ForecastRecord(method, "available", values=values, categories=categories, **archive)
