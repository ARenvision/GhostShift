from __future__ import annotations

import sqlite3
from typing import Any, Mapping

from ._base import BaseRepo


class SummaryRepo(BaseRepo):
    COLUMNS = (
        "run_id", "schema_version", "t_line_ticks", "t_finish_ticks",
        "correction_work_ticks", "defect_count", "category_totals_json",
        "full_stop_ticks", "slowdown_loss_ticks", "interruption_count", "queue_peak",
        "accepted_at_shift_end", "empty_schedule", "metrics_json", "created_at",
    )

    def insert(self, row: Mapping[str, Any]) -> None:
        values = {"empty_schedule": 0, **row}
        self._insert("run_summary", self.COLUMNS, values)

    def get(self, run_id: str) -> sqlite3.Row | None:
        return self.conn.execute(
            "SELECT * FROM run_summary WHERE run_id = ?", (run_id,)
        ).fetchone()
