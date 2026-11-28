"""Connection factory and transaction boundary (task 11.2, Requirements 11.18, 11.20)."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from ghostshift import DATA_DIR
from ghostshift.persistence.migrate import migrate

DEFAULT_DB_NAME = "ghostshift.sqlite3"


def default_db_path() -> Path:
    return DATA_DIR / DEFAULT_DB_NAME


def connect(path: str | Path | None = None) -> sqlite3.Connection:
    """Open the database, set pragmas, and apply pending migrations."""
    db_path = Path(path) if path is not None else default_db_path()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA synchronous = NORMAL")
    try:
        migrate(conn)
    except BaseException:
        conn.close()
        raise
    return conn


@contextmanager
def unit_of_work(conn: sqlite3.Connection, write: bool = True) -> Iterator[sqlite3.Connection]:
    """One transaction: commit on success, roll back on any exception, including a failed COMMIT."""
    conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
    try:
        yield conn
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    else:
        try:
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise


def next_seq(conn: sqlite3.Connection) -> int:
    """Allocate the next value of the global monotonic ledger."""
    cur = conn.execute("INSERT INTO ledger DEFAULT VALUES")
    return int(cur.lastrowid)
