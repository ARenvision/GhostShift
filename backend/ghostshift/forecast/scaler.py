"""Standardization fitted on the current training window only (Requirement 13)."""

from __future__ import annotations

import numpy as np
from sklearn.preprocessing import StandardScaler


class WindowScaler:
    """Wrapper around StandardScaler.

    Zero-variance columns get scale 1.0 (StandardScaler behavior), so
    transforms never divide by zero.
    """

    def __init__(self) -> None:
        self._scaler = StandardScaler()
        self._fitted = False

    def fit(self, data: np.ndarray) -> "WindowScaler":
        arr = np.asarray(data, dtype=float)
        if arr.ndim != 2 or arr.shape[0] < 1:
            raise ValueError("scaler needs at least one example")
        self._scaler.fit(arr)
        self._fitted = True
        return self

    def _check(self) -> None:
        if not self._fitted:
            raise ValueError("scaler is not fitted")

    @property
    def mean(self) -> np.ndarray:
        self._check()
        return self._scaler.mean_

    @property
    def scale(self) -> np.ndarray:
        self._check()
        return self._scaler.scale_

    def transform(self, data: np.ndarray) -> np.ndarray:
        self._check()
        return self._scaler.transform(np.atleast_2d(np.asarray(data, dtype=float)))

    def inverse_transform(self, data: np.ndarray) -> np.ndarray:
        self._check()
        return self._scaler.inverse_transform(np.atleast_2d(np.asarray(data, dtype=float)))

    def to_json(self) -> dict[str, list[float]]:
        return {"mean": [float(v) for v in self.mean], "scale": [float(v) for v in self.scale]}


def fit_scalers(X: np.ndarray, Y: np.ndarray) -> tuple[WindowScaler, WindowScaler]:
    """Fit the X and Y scalers on the training window's examples only."""
    return WindowScaler().fit(X), WindowScaler().fit(Y)
