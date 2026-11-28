"""Basic migration checks (task 11.1). Fuller tests arrive with task 11.5."""

from __future__ import annotations

import sqlite3

from ghostshift.persistence.migrate import discover_migrations, migrate

EXPECTED_TABLES = {
    "schema_migration", "ledger", "config_snapshot", "plan", "plan_change",
    "forecast", "forecast_value", "forecast_category", "run", "package",
    "interruption", "run_event", "run_summary", "staffing_analysis",
    "whatif_result",
}


def _tables(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    return {r[0] for r in rows}


def test_fresh_database_gets_all_tables_and_version(tmp_path) -> None:
    conn = sqlite3.connect(str(tmp_path / "t.sqlite3"))
    try:
        latest = discover_migrations()[-1][0]
        versions = [v for v, _ in discover_migrations()]
        assert versions[:2] == [1, 2]
        assert migrate(conn) == versions
        assert EXPECTED_TABLES <= _tables(conn)
        assert conn.execute("PRAGMA user_version").fetchone()[0] == latest
        rows = conn.execute(
            "SELECT version FROM schema_migration ORDER BY version"
        ).fetchall()
        assert [r[0] for r in rows] == versions
    finally:
        conn.close()


def test_second_run_is_noop(tmp_path) -> None:
    conn = sqlite3.connect(str(tmp_path / "t.sqlite3"))
    try:
        migrate(conn)
        assert migrate(conn) == []
        count = conn.execute("SELECT COUNT(*) FROM schema_migration").fetchone()[0]
        assert count == len(discover_migrations())
    finally:
        conn.close()


def test_foreign_keys_are_on(tmp_path) -> None:
    conn = sqlite3.connect(str(tmp_path / "t.sqlite3"))
    try:
        migrate(conn)
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    finally:
        conn.close()
