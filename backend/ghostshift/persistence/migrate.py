"""Forward-only SQLite migration runner (task 11.1, Requirements 11.18, 11.19).

Numbered ``NNNN_name.sql`` files in the ``schema`` directory next to this
module are applied in order. Each file runs inside one transaction together
with its ``schema_migration`` row and the ``PRAGMA user_version`` update, so a
failure leaves the database at the previous version. Re-running is a no-op.
"""

from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_DIR = Path(__file__).resolve().parent / "schema"
_NAME = re.compile(r"^(\d{4})_[A-Za-z0-9_]+\.sql$")


def discover_migrations(schema_dir: Path = SCHEMA_DIR) -> list[tuple[int, Path]]:
    """Return ``(version, path)`` pairs sorted by version."""
    found: list[tuple[int, Path]] = []
    for path in schema_dir.iterdir():
        match = _NAME.match(path.name)
        if path.is_file() and match:
            found.append((int(match.group(1)), path))
    found.sort(key=lambda item: item[0])
    versions = [v for v, _ in found]
    if len(set(versions)) != len(versions):
        raise ValueError("duplicate migration version numbers")
    return found


def _statements(script: str) -> list[str]:
    """Split a SQL script into complete statements (trigger-safe)."""
    out: list[str] = []
    buf = ""
    for line in script.splitlines(keepends=True):
        buf += line
        if sqlite3.complete_statement(buf):
            if buf.strip():
                out.append(buf)
            buf = ""
    if buf.strip():
        raise ValueError("incomplete SQL statement at end of migration")
    return out


def current_version(conn: sqlite3.Connection) -> int:
    return int(conn.execute("PRAGMA user_version").fetchone()[0])


def migrate(conn: sqlite3.Connection, schema_dir: Path = SCHEMA_DIR) -> list[int]:
    """Apply pending migrations. Returns the versions applied by this call."""
    conn.isolation_level = None  # explicit transaction control
    conn.execute("PRAGMA foreign_keys = ON")
    applied: list[int] = []
    for version, path in discover_migrations(schema_dir):
        if version <= current_version(conn):
            continue
        statements = _statements(path.read_text(encoding="utf-8"))
        conn.execute("BEGIN IMMEDIATE")
        try:
            # Another connection may have applied it while we waited.
            if version <= current_version(conn):
                conn.execute("ROLLBACK")
                continue
            if version > 1:
                expected = version - 1
                if current_version(conn) != expected:
                    raise RuntimeError(
                        f"migration {version} requires version {expected}"
                    )
            elif current_version(conn) != 0:
                raise RuntimeError("migration 1 requires an empty database")
            for statement in statements:
                conn.execute(statement)
            conn.execute(
                "INSERT INTO schema_migration (version, applied_at) VALUES (?, ?)",
                (version, datetime.now(timezone.utc).isoformat()),
            )
            conn.execute(f"PRAGMA user_version = {int(version)}")
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        applied.append(version)
    return applied


def migrate_path(db_path: str | Path) -> list[int]:
    """Open ``db_path``, migrate it, and close the connection."""
    conn = sqlite3.connect(str(db_path))
    try:
        return migrate(conn)
    finally:
        conn.close()
