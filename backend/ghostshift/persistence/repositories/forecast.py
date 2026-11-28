from __future__ import annotations

import sqlite3
from typing import Any, Iterable, Mapping

from ._base import BaseRepo


class ForecastRepo(BaseRepo):
    COLUMNS = (
        "id", "schema_version", "plan_id", "method", "status", "unavailable_reason",
        "fallback_identity", "warnings_json", "model_params_json", "scaling_json",
        "training_run_ids_json", "library_versions_json", "training_example_count",
        "commit_seq", "created_at",
    )
    VALUE_COLUMNS = (
        "forecast_id", "outcome", "raw_value", "adjusted_value", "unit", "adjustments_json",
    )
    CATEGORY_COLUMNS = ("forecast_id", "category", "share", "expected_count")

    def insert(self, row: Mapping[str, Any]) -> None:
        self._insert("forecast", self.COLUMNS, row)

    def insert_values(self, rows: Iterable[Mapping[str, Any]]) -> None:
        self._insert_many("forecast_value", self.VALUE_COLUMNS, rows)

    def insert_categories(self, rows: Iterable[Mapping[str, Any]]) -> None:
        self._insert_many("forecast_category", self.CATEGORY_COLUMNS, rows)

    def get(self, forecast_id: str) -> sqlite3.Row | None:
        return self.conn.execute(
            "SELECT * FROM forecast WHERE id = ?", (forecast_id,)
        ).fetchone()

    def list_for_plan(self, plan_id: str) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM forecast WHERE plan_id = ? ORDER BY method", (plan_id,)
        ).fetchall()

    def list_values(self, forecast_id: str) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM forecast_value WHERE forecast_id = ? ORDER BY outcome",
            (forecast_id,),
        ).fetchall()

    def list_categories(self, forecast_id: str) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM forecast_category WHERE forecast_id = ? ORDER BY category",
            (forecast_id,),
        ).fetchall()
