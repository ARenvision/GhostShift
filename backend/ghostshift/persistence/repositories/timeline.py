from __future__ import annotations

import sqlite3
from typing import Any, Iterable, Mapping

from ._base import BaseRepo


class TimelineRepo(BaseRepo):
    PACKAGE_COLUMNS = (
        "run_id", "package_id", "release_ticks", "category", "duration_ticks",
        "worker_id", "start_ticks", "finish_ticks",
    )
    INTERRUPTION_COLUMNS = (
        "run_id", "event_id", "checkpoint_package", "kind", "duration_ticks",
        "start_ticks", "end_ticks", "delay_ticks",
    )
    EVENT_COLUMNS = (
        "run_id", "seq", "time_ticks", "phase", "kind", "package_id", "worker_id",
        "interruption_event_id", "payload_json",
    )

    def insert_packages(self, rows: Iterable[Mapping[str, Any]]) -> None:
        self._insert_many("package", self.PACKAGE_COLUMNS, rows)

    def insert_interruptions(self, rows: Iterable[Mapping[str, Any]]) -> None:
        self._insert_many("interruption", self.INTERRUPTION_COLUMNS, rows)

    def insert_events(self, rows: Iterable[Mapping[str, Any]]) -> None:
        self._insert_many("run_event", self.EVENT_COLUMNS, rows)

    def list_packages(self, run_id: str) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM package WHERE run_id = ? ORDER BY package_id", (run_id,)
        ).fetchall()

    def list_interruptions(self, run_id: str) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM interruption WHERE run_id = ? ORDER BY event_id", (run_id,)
        ).fetchall()

    def count_packages(self, run_id: str) -> int:
        return int(self.conn.execute(
            "SELECT COUNT(*) FROM package WHERE run_id = ?", (run_id,)
        ).fetchone()[0])

    def count_events(self, run_id: str) -> int:
        return int(self.conn.execute(
            "SELECT COUNT(*) FROM run_event WHERE run_id = ?", (run_id,)
        ).fetchone()[0])

    def events_after(self, run_id: str, after_seq: int, up_to_ticks: int) -> list[sqlite3.Row]:
        """Events with seq > after_seq and time_ticks <= up_to_ticks (inclusive), by seq."""
        return self.conn.execute(
            "SELECT * FROM run_event WHERE run_id = ? AND seq > ? AND time_ticks <= ? "
            "ORDER BY seq",
            (run_id, after_seq, up_to_ticks),
        ).fetchall()
