"""Comparable-history query (task 11.4, DDR-16, Requirements 11.21, 12)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ._base import BaseRepo

SUMMARY_FIELDS = (
    "t_line_ticks", "t_finish_ticks", "correction_work_ticks", "defect_count",
    "category_totals_json", "full_stop_ticks", "slowdown_loss_ticks",
    "interruption_count", "queue_peak", "accepted_at_shift_end", "empty_schedule",
    "metrics_json",
)


@dataclass(frozen=True)
class ComparableHistory:
    run_ids: tuple[str, ...]  # oldest first
    runs: tuple[dict[str, Any], ...]  # same order; id, origin, completion_seq, summary fields

    @property
    def used_count(self) -> int:
        return len(self.run_ids)


class HistoryRepo(BaseRepo):
    def comparable_history(self, comparable_key: str, window_length: int) -> ComparableHistory:
        """Latest ``window_length`` completed production Runs with the key, oldest first.

        Only the ``run`` table is read, so replays and what-ifs (``whatif_result``)
        can never appear. Generated Runs are included.
        """
        if window_length < 1:
            raise ValueError("window_length must be at least 1")
        cols = ", ".join(f"s.{c}" for c in SUMMARY_FIELDS)
        cur = self.conn.execute(
            f"SELECT r.id, r.origin, r.completion_seq, {cols} FROM run r "
            "JOIN config_snapshot c ON c.id = r.config_id "
            "JOIN run_summary s ON s.run_id = r.id "
            "WHERE r.state = 'completed' AND c.comparable_key = ? "
            "ORDER BY r.completion_seq DESC LIMIT ?",
            (comparable_key, window_length),
        )
        names = [d[0] for d in cur.description]  # works with or without a row factory
        rows = cur.fetchall()
        runs = tuple(dict(zip(names, tuple(row))) for row in reversed(rows))
        return ComparableHistory(tuple(r["id"] for r in runs), runs)
