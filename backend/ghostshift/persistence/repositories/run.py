from __future__ import annotations

import sqlite3
from typing import Any, Mapping

from ._base import BaseRepo


class RunRepo(BaseRepo):
    PLANNED_COLUMNS = (
        "id", "schema_version", "plan_id", "config_id", "origin", "state",
        "engine_version", "created_at",
    )

    def insert_planned(self, row: Mapping[str, Any]) -> None:
        values = {"origin": "interactive", "state": "planned", **row}
        self._insert("run", self.PLANNED_COLUMNS, values)

    def get(self, run_id: str) -> sqlite3.Row | None:
        return self.conn.execute("SELECT * FROM run WHERE id = ?", (run_id,)).fetchone()

    def get_by_plan(self, plan_id: str) -> sqlite3.Row | None:
        return self.conn.execute("SELECT * FROM run WHERE plan_id = ?", (plan_id,)).fetchone()

    def get_active(self) -> sqlite3.Row | None:
        """The running or paused Run, or None."""
        return self.conn.execute(
            "SELECT * FROM run WHERE state IN ('running','paused')"
        ).fetchone()

    def list(self, state: str | None = None) -> list[sqlite3.Row]:
        if state is None:
            return self.conn.execute("SELECT * FROM run ORDER BY created_at, id").fetchall()
        return self.conn.execute(
            "SELECT * FROM run WHERE state = ? ORDER BY created_at, id", (state,)
        ).fetchall()

    def set_state(self, run_id: str, state: str, **extra: Any) -> None:
        """Set the state plus optional columns from the fixed allow-list."""
        allowed = {
            "failure_reason", "started_seq", "started_at", "completion_seq",
            "completed_at", "ended_at", "recovery_epoch", "root_seed",
            "rng_details_json", "realization_hash", "clock_ticks", "event_cursor",
            "sample_id",
        }
        unknown = set(extra) - allowed
        if unknown:
            raise ValueError(f"unsupported run columns: {sorted(unknown)}")
        names = ["state", *extra]
        assignments = ", ".join(f"{n} = ?" for n in names)
        self.conn.execute(
            f"UPDATE run SET {assignments} WHERE id = ?",
            (state, *extra.values(), run_id),
        )

    def update_clock(
        self, run_id: str, clock_ticks: int, event_cursor: int, sample_id: int
    ) -> None:
        self.conn.execute(
            "UPDATE run SET clock_ticks = ?, event_cursor = ?, sample_id = ? WHERE id = ?",
            (clock_ticks, event_cursor, sample_id, run_id),
        )

    def set_playback_speed(self, run_id: str, speed: int) -> None:
        self.conn.execute("UPDATE run SET playback_speed = ? WHERE id = ?", (speed, run_id))
