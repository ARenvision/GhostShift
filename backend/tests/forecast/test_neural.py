"""Tests for forecast/neural.py (Requirements 13.1, 13.2, 13.8 to 13.11)."""

from __future__ import annotations

from ghostshift.forecast import neural
from ghostshift.forecast.features import OUTCOME_NAMES, HistorySummary
from ghostshift.forecast.neural import MODEL_SEED, neural_forecast


def _run(i: int) -> HistorySummary:
    n = 120 + (i * 17) % 60
    E = n * (2.5 + (i % 3) * 0.5)
    F = float((i * 7) % 20)
    S = float((i * 5) % 15)
    return HistorySummary(n=n, E=E, F=F, S=S, C=400 + F + S + E / 2)


def _history(m: int) -> list[HistorySummary]:
    return [_run(i) for i in range(m)]


def test_fewer_than_five_runs_unavailable() -> None:
    result = neural_forecast(_history(4))
    assert result.status == "unavailable"
    assert result.reason == "insufficient_history"
    assert result.raw_prediction is None
    assert result.fallback_identity is None


def test_five_runs_give_four_examples_and_five_outputs() -> None:
    result = neural_forecast(_history(5))
    assert result.status == "available"
    assert result.training_example_count == 4
    assert set(result.raw_prediction) == set(OUTCOME_NAMES)
    assert len(result.raw_prediction) == 5
    assert set(result.scaling_json) == {"x", "y"}
    assert result.fallback_identity is None
    assert "scikit-learn" in result.library_versions


def test_deterministic() -> None:
    a = neural_forecast(_history(8))
    b = neural_forecast(_history(8))
    assert a.raw_prediction == b.raw_prediction
    assert a.scaling_json == b.scaling_json


def test_convergence_warning_captured(monkeypatch) -> None:
    monkeypatch.setattr(neural, "MAX_ITER", 1)
    result = neural_forecast(_history(8))
    assert result.status == "available"
    assert any("ConvergenceWarning" in w for w in result.warnings)
    assert result.model_params["max_iter"] == 1


def test_model_params_match_configuration() -> None:
    assert neural_forecast(_history(6)).model_params == {
        "hidden_layer_sizes": [4],
        "activation": "tanh",
        "solver": "lbfgs",
        "alpha": 1.0,
        "max_iter": 2000,
        "early_stopping": False,
        "random_state": MODEL_SEED,
    }


def test_fit_failure_reports_error_text() -> None:
    history = _history(6)
    history[2] = HistorySummary(n=150, E=float("nan"), F=1.0, S=1.0, C=500.0)
    result = neural_forecast(history)
    assert result.status == "unavailable"
    assert result.reason and result.reason != "insufficient_history"
    assert result.raw_prediction is None


def test_run_after_window_does_not_change_prediction() -> None:
    window = _history(7)
    before = neural_forecast(window)
    extended = window + [_run(99)]
    _ = neural_forecast(extended)  # a different window, kept elsewhere
    assert neural_forecast(window).raw_prediction == before.raw_prediction
