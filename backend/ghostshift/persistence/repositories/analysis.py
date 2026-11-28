from __future__ import annotations

import sqlite3
from typing import Any, Mapping

from ._base import BaseRepo


class AnalysisRepo(BaseRepo):
    STAFFING_COLUMNS = (
        "run_id", "constraint_kind", "late_packages_json", "min_workers",
        "additional_employees", "capacity_reference", "result_json",
    )
    WHATIF_COLUMNS = (
        "id", "run_id", "kind", "workers", "matches_original", "result_json", "created_at",
    )

    def insert_staffing_analysis(self, row: Mapping[str, Any]) -> None:
        values = {
            "constraint_kind": None, "late_packages_json": None, "min_workers": None,
            "additional_employees": None, **row,
        }
        self._insert("staffing_analysis", self.STAFFING_COLUMNS, values)

    def get_staffing_analysis(self, run_id: str) -> sqlite3.Row | None:
        return self.conn.execute(
            "SELECT * FROM staffing_analysis WHERE run_id = ?", (run_id,)
        ).fetchone()

    def insert_whatif_result(self, row: Mapping[str, Any]) -> None:
        values = {"workers": None, "matches_original": None, **row}
        self._insert("whatif_result", self.WHATIF_COLUMNS, values)

    def get_whatif_result(self, result_id: str) -> sqlite3.Row | None:
        return self.conn.execute(
            "SELECT * FROM whatif_result WHERE id = ?", (result_id,)
        ).fetchone()

    def list_whatif_results(self, run_id: str) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM whatif_result WHERE run_id = ? ORDER BY created_at, id", (run_id,)
        ).fetchall()
