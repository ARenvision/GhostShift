"""Neural_Forecast (Requirements 13.1, 13.2, 13.8 to 13.11; design "Neural_Forecast").

Operating default PD-5: one small MLPRegressor, fitted on the current window
only. Bounds are not applied here (task 13.4 owns them).
"""

from __future__ import annotations

import warnings
from dataclasses import dataclass, field
from typing import Any, Sequence

import numpy as np
import sklearn
from sklearn.neural_network import MLPRegressor

from ghostshift.forecast.features import (
    OUTCOME_NAMES,
    HistorySummary,
    forecast_input,
    training_pairs,
)
from ghostshift.forecast.scaler import fit_scalers

MODEL_SEED = 20240601  # fixed constant, independent of any Root_Seed (PD-5)
MIN_COMPARABLE_RUNS = 5
HIDDEN_LAYER_SIZES = (4,)
ACTIVATION = "tanh"
SOLVER = "lbfgs"
ALPHA = 1.0
MAX_ITER = 2000


def model_params(max_iter: int | None = None) -> dict[str, Any]:
    return {
        "hidden_layer_sizes": list(HIDDEN_LAYER_SIZES),
        "activation": ACTIVATION,
        "solver": SOLVER,
        "alpha": ALPHA,
        "max_iter": MAX_ITER if max_iter is None else max_iter,
        "early_stopping": False,
        "random_state": MODEL_SEED,
    }


def library_versions() -> dict[str, str]:
    return {"scikit-learn": sklearn.__version__, "numpy": np.__version__}


@dataclass(frozen=True)
class NeuralForecast:
    status: str  # "available" | "unavailable"
    reason: str | None
    raw_prediction: dict[str, float] | None
    warnings: list[str] = field(default_factory=list)
    model_params: dict[str, Any] = field(default_factory=model_params)
    scaling_json: dict[str, Any] | None = None
    training_example_count: int = 0
    library_versions: dict[str, str] = field(default_factory=library_versions)
    fallback_identity: str | None = None


def neural_forecast(history: Sequence[HistorySummary]) -> NeuralForecast:
    """Forecast the next run's five outcomes from ``history`` (oldest first)."""
    m = len(history)
    params = model_params()
    if m < MIN_COMPARABLE_RUNS:
        return NeuralForecast(
            status="unavailable",
            reason="insufficient_history",
            raw_prediction=None,
            model_params=params,
            training_example_count=max(m - 1, 0),
        )

    X, Y = training_pairs(history)
    recorded: list[str] = []
    try:
        x_scaler, y_scaler = fit_scalers(X, Y)
        model = MLPRegressor(
            hidden_layer_sizes=HIDDEN_LAYER_SIZES,
            activation=ACTIVATION,
            solver=SOLVER,
            alpha=ALPHA,
            max_iter=params["max_iter"],
            early_stopping=False,
            random_state=MODEL_SEED,
        )
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            model.fit(x_scaler.transform(X), y_scaler.transform(Y))
        recorded = [f"{w.category.__name__}: {w.message}" for w in caught]
        scaled_out = model.predict(x_scaler.transform(forecast_input(history)))
        raw = y_scaler.inverse_transform(np.asarray(scaled_out).reshape(1, -1))[0]
        prediction = {name: float(v) for name, v in zip(OUTCOME_NAMES, raw)}
        scaling = {"x": x_scaler.to_json(), "y": y_scaler.to_json()}
    except Exception as exc:  # fit failure is reported, never hidden (13.10)
        return NeuralForecast(
            status="unavailable",
            reason=str(exc) or type(exc).__name__,
            raw_prediction=None,
            warnings=recorded,
            model_params=params,
            training_example_count=int(X.shape[0]),
        )

    return NeuralForecast(
        status="available",
        reason=None,
        raw_prediction=prediction,
        warnings=recorded,
        model_params=params,
        scaling_json=scaling,
        training_example_count=int(X.shape[0]),
    )
