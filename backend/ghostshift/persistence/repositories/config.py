from __future__ import annotations

import sqlite3
from typing import Any, Mapping

from ._base import BaseRepo


class ConfigRepo(BaseRepo):
    COLUMNS = (
        "id", "schema_version", "config_fingerprint", "comparable_key",
        "config_json", "engine_version", "created_at",
    )

    def insert(self, row: Mapping[str, Any]) -> None:
        self._insert("config_snapshot", self.COLUMNS, row)

    def get(self, config_id: str) -> sqlite3.Row | None:
        return self.conn.execute(
            "SELECT * FROM config_snapshot WHERE id = ?", (config_id,)
        ).fetchone()

    def get_by_fingerprint(self, fingerprint: str) -> sqlite3.Row | None:
        return self.conn.execute(
            "SELECT * FROM config_snapshot WHERE config_fingerprint = ?", (fingerprint,)
        ).fetchone()
