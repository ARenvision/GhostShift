from __future__ import annotations

import sqlite3
from typing import Any, Mapping

from ._base import BaseRepo


class PlanRepo(BaseRepo):
    COLUMNS = (
        "id", "schema_version", "config_id", "window_length", "eligible_count",
        "history_run_ids_json", "forecast_fingerprint", "basis", "target_values_json",
        "initial_basis", "initial_target_values_json", "frozen_seq", "commit_seq",
        "created_at",
    )
    CHANGE_COLUMNS = (
        "id", "plan_id", "change_seq", "changed_at", "field", "old_value", "new_value",
    )

    def insert(self, row: Mapping[str, Any]) -> None:
        self._insert("plan", self.COLUMNS, row)

    def get(self, plan_id: str) -> sqlite3.Row | None:
        return self.conn.execute("SELECT * FROM plan WHERE id = ?", (plan_id,)).fetchone()

    def update_target(self, plan_id: str, basis: str, target_values_json: str) -> None:
        self.conn.execute(
            "UPDATE plan SET basis = ?, target_values_json = ? WHERE id = ?",
            (basis, target_values_json, plan_id),
        )

    def set_frozen_seq(self, plan_id: str, frozen_seq: int) -> None:
        self.conn.execute(
            "UPDATE plan SET frozen_seq = ? WHERE id = ?", (frozen_seq, plan_id)
        )

    def insert_change(self, row: Mapping[str, Any]) -> None:
        self._insert("plan_change", self.CHANGE_COLUMNS, row)

    def list_changes(self, plan_id: str) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM plan_change WHERE plan_id = ? ORDER BY change_seq", (plan_id,)
        ).fetchall()
