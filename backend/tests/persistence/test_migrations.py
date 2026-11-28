"""Migration runner tests (task 11.5, Requirements 11.18, 11.19)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from ghostshift.persistence.migrate import (
    current_version,
    discover_migrations,
    migrate,
    migrate_path,
)

BASE = (
    "CREATE TABLE schema_migration ("
    "version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL);\n"
    "CREATE TABLE order_log (id INTEGER PRIMARY KEY, tag TEXT);\n"
)


def _write(d: Path, name: str, sql: str) -> None:
    (d / name).write_text(sql, encoding="utf-8")


def _tables(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    return {r[0] for r in rows}


def _versions(conn: sqlite3.Connection) -> list[int]:
    rows = conn.execute("SELECT version FROM schema_migration ORDER BY version")
    return [r[0] for r in rows]


@pytest.fixture
def conn(tmp_path):
    c = sqlite3.connect(str(tmp_path / "t.sqlite3"))
    yield c
    c.close()


def _schema(tmp_path: Path) -> Path:
    d = tmp_path / "schema"
    d.mkdir()
    return d


def test_discovery_is_numeric_not_creation_order(tmp_path) -> None:
    d = _schema(tmp_path)
    _write(d, "0010_c.sql", "SELECT 1;")
    _write(d, "0002_b.sql", "SELECT 1;")
    _write(d, "0001_a.sql", "SELECT 1;")
    assert [v for v, _ in discover_migrations(d)] == [1, 2, 10]


def test_applied_in_numeric_order_with_matching_bookkeeping(tmp_path, conn) -> None:
    d = _schema(tmp_path)
    # Written in reverse so creation order differs from version order.
    _write(d, "0003_c.sql", "INSERT INTO order_log (tag) VALUES ('c');")
    _write(d, "0002_b.sql", "INSERT INTO order_log (tag) VALUES ('b');")
    _write(d, "0001_a.sql", BASE + "INSERT INTO order_log (tag) VALUES ('a');")
    assert migrate(conn, d) == [1, 2, 3]
    tags = [r[0] for r in conn.execute("SELECT tag FROM order_log ORDER BY id")]
    assert tags == ["a", "b", "c"]
    assert _versions(conn) == [1, 2, 3]
    assert current_version(conn) == 3
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 3


def test_version_gap_is_rejected_and_rolled_back(tmp_path, conn) -> None:
    d = _schema(tmp_path)
    _write(d, "0001_a.sql", BASE)
    _write(d, "0010_c.sql", "CREATE TABLE gap (x INTEGER);")
    with pytest.raises(RuntimeError):
        migrate(conn, d)
    assert current_version(conn) == 1
    assert "gap" not in _tables(conn)
    assert _versions(conn) == [1]


def test_rerun_is_noop(tmp_path, conn) -> None:
    d = _schema(tmp_path)
    _write(d, "0001_a.sql", BASE)
    _write(d, "0002_b.sql", "CREATE TABLE b (x INTEGER);")
    assert migrate(conn, d) == [1, 2]
    assert migrate(conn, d) == []
    assert _versions(conn) == [1, 2]
    assert current_version(conn) == 2


def test_failing_migration_rolls_back_entirely(tmp_path, conn) -> None:
    d = _schema(tmp_path)
    _write(d, "0001_a.sql", BASE)
    _write(
        d,
        "0002_bad.sql",
        "CREATE TABLE partial (x INTEGER);\n"
        "INSERT INTO partial (x) VALUES (1);\n"
        "INSERT INTO no_such_table (x) VALUES (1);\n",
    )
    with pytest.raises(sqlite3.Error):
        migrate(conn, d)
    assert current_version(conn) == 1
    assert _versions(conn) == [1]
    assert "partial" not in _tables(conn)
    assert not conn.in_transaction


def test_duplicate_version_numbers_raise(tmp_path) -> None:
    d = _schema(tmp_path)
    _write(d, "0001_a.sql", BASE)
    _write(d, "0001_other.sql", "SELECT 1;")
    with pytest.raises(ValueError):
        discover_migrations(d)


def test_non_matching_filenames_are_ignored(tmp_path, conn) -> None:
    d = _schema(tmp_path)
    _write(d, "0001_a.sql", BASE)
    for name in ("readme.txt", "1_short.sql", "00002_long.sql",
                 "0002_b.txt", "0002-b.sql", "0003_x.sql.bak", "0004_.sql"):
        _write(d, name, "CREATE TABLE ignored (x INTEGER);")
    assert [p.name for _, p in discover_migrations(d)] == ["0001_a.sql"]
    assert migrate(conn, d) == [1]
    assert "ignored" not in _tables(conn)


def test_trigger_body_with_semicolons_is_applied(tmp_path, conn) -> None:
    d = _schema(tmp_path)
    _write(
        d,
        "0001_a.sql",
        BASE
        + "CREATE TABLE audit (n INTEGER);\n"
        "CREATE TRIGGER order_log_ai AFTER INSERT ON order_log\n"
        "BEGIN\n"
        "  INSERT INTO audit (n) VALUES (NEW.id);\n"
        "  INSERT INTO audit (n) VALUES (NEW.id * 10);\n"
        "END;\n",
    )
    assert migrate(conn, d) == [1]
    conn.execute("INSERT INTO order_log (tag) VALUES ('x')")
    assert [r[0] for r in conn.execute("SELECT n FROM audit ORDER BY n")] == [1, 10]


def test_real_schema_via_migrate_path_and_reopen(tmp_path) -> None:
    db = tmp_path / "real.sqlite3"
    versions = [v for v, _ in discover_migrations()]
    assert migrate_path(db) == versions
    conn = sqlite3.connect(str(db))
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == versions[-1]
        assert _versions(conn) == versions
        assert conn.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='trigger'"
        ).fetchone()[0] > 0
    finally:
        conn.close()
    assert migrate_path(db) == []
    conn = sqlite3.connect(str(db))
    try:
        assert _versions(conn) == versions
        assert conn.execute("PRAGMA user_version").fetchone()[0] == versions[-1]
    finally:
        conn.close()
