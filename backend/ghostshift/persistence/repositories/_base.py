"""Shared helpers for thin repositories. Repositories never commit."""

from __future__ import annotations

import sqlite3
from typing import Any, Iterable, Mapping, Sequence


class BaseRepo:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def _insert(self, table: str, columns: Sequence[str], row: Mapping[str, Any]) -> None:
        # Table and column names are class constants, never user input.
        marks = ", ".join("?" for _ in columns)
        sql = f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({marks})"
        self.conn.execute(sql, tuple(row[c] for c in columns))

    def _insert_many(
        self, table: str, columns: Sequence[str], rows: Iterable[Mapping[str, Any]]
    ) -> None:
        marks = ", ".join("?" for _ in columns)
        sql = f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({marks})"
        self.conn.executemany(sql, [tuple(r[c] for c in columns) for r in rows])
