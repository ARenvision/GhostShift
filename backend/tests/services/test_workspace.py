"""Workspace archive, fresh start, and restore on temporary databases only (task 22.10, DDR-18).

Never touches data/ghostshift.sqlite3: every database is created under pytest's tmp_path.
"""

from __future__ import annotations

import sqlite3
import threading
import time

import pytest

from ghostshift.persistence.db import connect
from ghostshift.services import workspace as ws
from ghostshift.services.plans import OUTCOMES, ForecastPair, ForecastRecord, ForecastValue, PlanService
from ghostshift.services.runs import RunService

TARGETS = {"defect_count": 150, "correction_effort_min": 525, "full_stop_min": 0, "slowdown_loss_min": 0, "finish_min": 470}


class StubProvider:
    def forecast(self, history, window_length, spec):
        values = tuple(ForecastValue(o, 1.0, 2.0, "count" if o == "defect_count" else "minutes") for o in OUTCOMES)
        return ForecastPair(
            neural=ForecastRecord("neural", "unavailable", "insufficient_history"),
            baseline=ForecastRecord("baseline", "available", values=values),
        )


def plan(conn) -> dict:
    return PlanService(conn, StubProvider()).create_plan(5, "entered", TARGETS)


@pytest.fixture()
def populated(tmp_path):
    """A workspace with one completed Run (summary and staffing analysis) and one planned Run."""
    path = tmp_path / "ws" / "app.sqlite3"
    conn = connect(path)
    try:
        first = plan(conn)
        RunService(conn, seed_source=lambda: 11).start(first["run_id"])
        RunService(conn).finish(first["run_id"])
        plan(conn)
        before = ws.table_counts(conn)
    finally:
        conn.close()
    return path, before, first


def counts(path) -> dict[str, int]:
    conn = connect(path)
    try:
        return ws.table_counts(conn)
    finally:
        conn.close()


def archives(path) -> list:
    return ws.list_archives(path)


def test_fresh_start_empties_the_workspace_and_keeps_a_verified_archive(populated) -> None:
    path, before, first = populated
    assert before["run_summary"] == 1 and before["plan"] == 2
    t0 = time.monotonic()
    result = ws.start_fresh(path, ws.WorkspaceGate())
    assert time.monotonic() - t0 < 30
    after = counts(path)
    assert all(n == 0 for t, n in after.items() if t != "schema_migration"), after
    assert after["schema_migration"] == before["schema_migration"]
    assert result["current"] == {"plans": 0, "runs": 0, "completed_runs": 0, "planned_runs": 0}
    (archive,) = archives(path)
    assert archive["archive_id"] == result["archived"]["archive_id"]
    assert archive["completed_runs"] == 1 and archive["plans"] == 2
    copy = sqlite3.connect(ws.archive_path(path, archive["archive_id"]))
    try:
        assert ws.table_counts(copy) == before
        assert copy.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        copy.close()


def test_restore_recovers_history_after_archiving_newer_work(populated) -> None:
    path, before, first = populated
    gate = ws.WorkspaceGate()
    old = ws.start_fresh(path, gate)["archived"]["archive_id"]
    conn = connect(path)
    try:
        plan(conn)  # newer work in the fresh workspace
    finally:
        conn.close()
    result = ws.restore_archive(path, gate, old)
    assert counts(path) == before
    conn = connect(path)
    try:
        rid = first["run_id"]
        assert conn.execute("SELECT state FROM run WHERE id = ?", (rid,)).fetchone()[0] == "completed"
        assert conn.execute("SELECT COUNT(*) FROM run_summary WHERE run_id = ?", (rid,)).fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM staffing_analysis WHERE run_id = ?", (rid,)).fetchone()[0] == 1
    finally:
        conn.close()
    # The newer work was archived first, not discarded.
    newer = [a for a in archives(path) if a["archive_id"] == result["archived"]["archive_id"]]
    assert newer and newer[0]["plans"] == 1 and newer[0]["completed_runs"] == 0
    assert len(archives(path)) == 2


@pytest.mark.parametrize("pause", [False, True])
def test_running_or_paused_run_blocks_switching(tmp_path, pause) -> None:
    path = tmp_path / "ws" / "app.sqlite3"
    conn = connect(path)
    try:
        ids = plan(conn)
        RunService(conn, seed_source=lambda: 5).start(ids["run_id"])
        if pause:
            RunService(conn).pause(ids["run_id"])
        before = ws.table_counts(conn)
    finally:
        conn.close()
    with pytest.raises(ws.WorkspaceError) as err:
        ws.start_fresh(path, ws.WorkspaceGate())
    assert err.value.code == "WORKSPACE_BUSY" and "finish it or cancel it" in err.value.message.lower()
    assert counts(path) == before and archives(path) == []
    status = ws.workspace_status(path, ws.WorkspaceGate())
    assert status["can_switch"] is False and status["active_run"]["state"] == ("paused" if pause else "running")


def test_switch_waits_for_an_in_flight_mutation_then_gives_up_without_changes(populated) -> None:
    path, before, _ = populated
    gate = ws.WorkspaceGate()
    release = threading.Event()
    entered = threading.Event()

    def hold() -> None:
        with gate.mutation():
            entered.set()
            release.wait(10)

    t = threading.Thread(target=hold)
    t.start()
    entered.wait(5)
    try:
        t0 = time.monotonic()
        with pytest.raises(ws.WorkspaceError) as err:
            ws.start_fresh(path, gate, drain_timeout=0.3)
        assert err.value.code == "WORKSPACE_BUSY" and err.value.step == "gate"
        assert time.monotonic() - t0 < 5
        assert counts(path) == before and archives(path) == []
        assert gate.switching is False  # mutations are allowed again
    finally:
        release.set()
        t.join(5)


def test_mutations_are_refused_while_a_switch_holds_the_gate(populated) -> None:
    path, _, _ = populated
    gate = ws.WorkspaceGate()
    seen: list[str] = []

    def prepare(work, version):
        try:
            gate.enter_mutation()
            gate.exit_mutation()
            seen.append("allowed")
        except ws.WorkspaceError as exc:
            seen.append(exc.code)
        return ws.prepare_fresh(work, version)

    ws.switch_workspace(path, gate, prepare)
    assert seen == ["WORKSPACE_SWITCHING"]
    with gate.mutation():  # released afterwards
        pass


def test_a_held_write_lock_cannot_stall_the_replacement(populated) -> None:
    path, before, _ = populated
    other = sqlite3.connect(str(path), isolation_level=None)
    other.execute("BEGIN IMMEDIATE")  # another writer holds the workspace
    try:
        t0 = time.monotonic()
        with pytest.raises(ws.WorkspaceError) as err:
            ws.start_fresh(path, ws.WorkspaceGate(), deadline=1.0)
        elapsed = time.monotonic() - t0
        assert err.value.code == "WORKSPACE_INIT_FAILED" and err.value.step == "replace"
        assert "not changed" in err.value.message
        assert elapsed < 20, elapsed
    finally:
        other.execute("ROLLBACK")
        other.close()
    assert counts(path) == before
    (kept,) = archives(path)  # the verified archive is kept
    assert kept["completed_runs"] == 1


def test_archive_failure_changes_nothing(populated, monkeypatch) -> None:
    path, before, _ = populated

    def broken(*a, **k):
        raise ValueError("simulated verification failure")

    monkeypatch.setattr(ws, "verify_copy", broken)
    with pytest.raises(ws.WorkspaceError) as err:
        ws.start_fresh(path, ws.WorkspaceGate())
    assert err.value.code == "WORKSPACE_ARCHIVE_FAILED" and "Nothing was changed" in err.value.message
    assert counts(path) == before and archives(path) == []


def test_preparation_failure_keeps_the_archive_and_the_workspace(populated) -> None:
    path, before, _ = populated

    def broken(work, version):
        raise ws.WorkspaceError("WORKSPACE_INIT_FAILED", "simulated initialization failure.", "init")

    with pytest.raises(ws.WorkspaceError) as err:
        ws.switch_workspace(path, ws.WorkspaceGate(), broken)
    assert err.value.step == "init" and "not changed" in err.value.message
    assert counts(path) == before
    assert len(archives(path)) == 1


def test_a_failed_replacement_is_recovered_from_the_new_archive(populated, monkeypatch) -> None:
    path, before, _ = populated
    real = ws.replace_workspace
    calls = []

    def failing_once(db_path, source, deadline):
        calls.append(source)
        if len(calls) == 1:
            real(db_path, source, deadline)  # the workspace is now empty ...
            raise RuntimeError("simulated failure after the copy")  # ... and the step reports failure
        return real(db_path, source, deadline)

    monkeypatch.setattr(ws, "replace_workspace", failing_once)
    with pytest.raises(ws.WorkspaceError) as err:
        ws.start_fresh(path, ws.WorkspaceGate())
    assert "put back from the archive" in err.value.message
    assert counts(path) == before
    assert len(calls) == 2 and calls[1].parent.name == ws.ARCHIVE_DIR_NAME


def test_archive_fresh_restore_with_open_app_connection_and_status_polling(populated) -> None:
    """The server keeps a WAL connection open and the UI polls the archive list during a switch."""
    path, before, first = populated
    gate = ws.WorkspaceGate()
    app_conn = connect(path)  # kept open for the whole sequence, as the server does
    stop = threading.Event()
    errors: list[BaseException] = []

    def poll() -> None:
        while not stop.is_set():
            try:
                ws.list_archives(path)
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)

    poller = threading.Thread(target=poll)
    poller.start()
    try:
        app_conn.execute("SELECT COUNT(*) FROM plan").fetchone()
        old = ws.start_fresh(path, gate)["archived"]["archive_id"]
        assert counts(path)["plan"] == 0
        app_conn.execute("SELECT COUNT(*) FROM plan").fetchone()
        ws.restore_archive(path, gate, old)  # archives the empty workspace, then restores
        assert counts(path) == before
    finally:
        stop.set()
        poller.join(10)
        app_conn.close()
    assert not errors, errors
    assert len(archives(path)) == 2
    assert not list(ws.archive_dir(path).glob("*.partial")) and not list(ws.archive_dir(path).glob("*-wal"))


@pytest.mark.parametrize("name", ["../app", "app", "workspace-1", "workspace-20260101T000000000000Z"])
def test_archive_names_are_validated(tmp_path, name) -> None:
    path = tmp_path / "ws" / "app.sqlite3"
    connect(path).close()
    with pytest.raises(ws.WorkspaceError) as err:
        ws.restore_archive(path, ws.WorkspaceGate(), name)
    assert err.value.code == "ARCHIVE_NOT_FOUND"
