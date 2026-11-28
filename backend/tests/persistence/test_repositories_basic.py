"""Basic tests for the connection factory, unit_of_work, and repositories (task 11.2)."""

import pytest

from ghostshift.persistence.db import connect, next_seq, unit_of_work
from ghostshift.persistence.repositories import (
    ConfigRepo, PlanRepo, RunRepo, TimelineRepo,
)


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "sub" / "t.sqlite3")
    yield c
    c.close()


def _config(i=1):
    return {
        "id": f"cfg{i}", "schema_version": 1, "config_fingerprint": f"fp{i}",
        "comparable_key": "ck", "config_json": "{}", "engine_version": "1.0.0",
        "created_at": "2024-01-01T00:00:00Z",
    }


def _plan(i=1):
    return {
        "id": f"plan{i}", "schema_version": 1, "config_id": f"cfg{i}",
        "window_length": 5, "eligible_count": 0, "history_run_ids_json": "[]",
        "forecast_fingerprint": "ff", "basis": "baseline", "target_values_json": "{}",
        "initial_basis": "baseline", "initial_target_values_json": "{}",
        "frozen_seq": None, "commit_seq": 1, "created_at": "2024-01-01T00:00:00Z",
    }


def _run(i=1):
    return {
        "id": f"run{i}", "schema_version": 1, "plan_id": f"plan{i}",
        "config_id": f"cfg{i}", "engine_version": "1.0.0",
        "created_at": "2024-01-01T00:00:00Z",
    }


def test_wal_and_pragmas(conn):
    assert conn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == 5000


def test_unit_of_work_commits(conn):
    with unit_of_work(conn):
        ConfigRepo(conn).insert(_config())
    assert not conn.in_transaction
    assert ConfigRepo(conn).get("cfg1")["config_fingerprint"] == "fp1"


def test_unit_of_work_rolls_back(conn):
    with pytest.raises(RuntimeError):
        with unit_of_work(conn):
            ConfigRepo(conn).insert(_config())
            raise RuntimeError("boom")
    assert not conn.in_transaction
    assert conn.execute("SELECT COUNT(*) FROM config_snapshot").fetchone()[0] == 0


def test_unit_of_work_rolls_back_base_exception(conn):
    with pytest.raises(KeyboardInterrupt):
        with unit_of_work(conn):
            ConfigRepo(conn).insert(_config())
            raise KeyboardInterrupt
    assert conn.execute("SELECT COUNT(*) FROM config_snapshot").fetchone()[0] == 0


def test_next_seq_increasing(conn):
    with unit_of_work(conn):
        seqs = [next_seq(conn) for _ in range(4)]
    assert seqs == sorted(seqs) and len(set(seqs)) == 4


def test_config_plan_run_round_trip(conn):
    with unit_of_work(conn):
        ConfigRepo(conn).insert(_config())
        PlanRepo(conn).insert(_plan())
        RunRepo(conn).insert_planned(_run())
    with unit_of_work(conn, write=False):
        assert PlanRepo(conn).get("plan1")["window_length"] == 5
        run = RunRepo(conn).get("run1")
        assert run["state"] == "planned" and run["origin"] == "interactive"
        assert RunRepo(conn).get_active() is None
    assert ConfigRepo(conn).get_by_fingerprint("fp1")["id"] == "cfg1"


def test_timeline_bulk_insert_and_events_after(conn):
    with unit_of_work(conn):
        ConfigRepo(conn).insert(_config())
        PlanRepo(conn).insert(_plan())
        RunRepo(conn).insert_planned(_run())
        t = TimelineRepo(conn)
        t.insert_packages([
            {"run_id": "run1", "package_id": i, "release_ticks": i * 2,
             "category": None, "duration_ticks": None, "worker_id": None,
             "start_ticks": None, "finish_ticks": None}
            for i in (1, 2, 3)
        ])
        t.insert_events([
            {"run_id": "run1", "seq": s, "time_ticks": tk, "phase": "a",
             "kind": "release_inspect", "package_id": s, "worker_id": None,
             "interruption_event_id": None, "payload_json": None}
            for s, tk in ((1, 10), (2, 20), (3, 30), (4, 40))
        ])
    assert t.count_packages("run1") == 3
    assert t.count_events("run1") == 4
    assert [r["seq"] for r in t.events_after("run1", 1, 30)] == [2, 3]
    assert [r["seq"] for r in t.events_after("run1", 0, 10)] == [1]
    assert t.events_after("run1", 4, 1000) == []
