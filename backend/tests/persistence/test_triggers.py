"""Trigger tests for migration 0002 (task 11.3; satisfies the intent of 11.6).

Uses a raw sqlite3 connection and ``migrate`` so it does not depend on db.py.
"""

from __future__ import annotations

import itertools
import sqlite3

import pytest

from ghostshift.persistence.migrate import migrate

STATES = ("planned", "running", "paused", "completed", "cancelled", "failed")
ALLOWED = {
    ("planned", "running"), ("planned", "cancelled"),
    ("running", "paused"), ("running", "completed"), ("running", "cancelled"),
    ("running", "failed"),
    ("paused", "running"), ("paused", "cancelled"), ("paused", "failed"),
}
_counter = itertools.count(1)


@pytest.fixture()
def conn(tmp_path):
    c = sqlite3.connect(str(tmp_path / "t.sqlite3"))
    migrate(c)
    c.execute(
        "INSERT INTO config_snapshot VALUES ('cfg',1,'fp','ck','{}','1.0','t')"
    )
    yield c
    c.close()


def add_plan(c, frozen_seq=None) -> str:
    pid = f"plan{next(_counter)}"
    c.execute(
        "INSERT INTO plan VALUES (?,1,'cfg',5,0,'[]','ffp','baseline','{}',"
        "'baseline','{}',?,1,'t')",
        (pid, frozen_seq),
    )
    return pid


def add_run(c, state="planned", frozen_seq=None) -> tuple[str, str]:
    pid = add_plan(c, frozen_seq)
    rid = f"run{next(_counter)}"
    c.execute(
        "INSERT INTO run (id, schema_version, plan_id, config_id, state, "
        "engine_version, created_at) VALUES (?,1,?,'cfg',?,'1.0','t')",
        (rid, pid, state),
    )
    return rid, pid


def add_summary(c, rid) -> None:
    c.execute(
        "INSERT INTO run_summary VALUES (?,1,0,0,0,0,'{}',0,0,0,0,0,0,'{}','t')",
        (rid,),
    )


def state_of(c, rid) -> str:
    return c.execute("SELECT state FROM run WHERE id=?", (rid,)).fetchone()[0]


def fails(c, sql, params=(), message=None) -> None:
    with pytest.raises(sqlite3.IntegrityError) as exc:
        c.execute(sql, params)
    if message is not None:
        assert message in str(exc.value)


@pytest.mark.parametrize(
    "src,dst", [p for p in itertools.product(STATES, STATES) if p[0] != p[1]]
)
def test_transition_table(conn, src, dst) -> None:
    rid, pid = add_run(conn, state=src)
    if (src, dst) == ("planned", "running"):
        conn.execute("UPDATE plan SET frozen_seq=1 WHERE id=?", (pid,))
    if (src, dst) == ("running", "completed"):
        add_summary(conn, rid)
    sql = "UPDATE run SET state=? WHERE id=?"
    if (src, dst) in ALLOWED:
        conn.execute(sql, (dst, rid))
        assert state_of(conn, rid) == dst
    else:
        fails(conn, sql, (dst, rid))
        assert state_of(conn, rid) == src


def test_illegal_transition_message(conn) -> None:
    rid, _ = add_run(conn, state="cancelled")
    fails(conn, "UPDATE run SET state='running' WHERE id=?", (rid,),
          "ILLEGAL_TRANSITION")


def test_second_active_run_fails_via_index(conn) -> None:
    add_run(conn, state="running")
    with pytest.raises(sqlite3.IntegrityError):
        add_run(conn, state="paused")
    rid, pid = add_run(conn, state="planned")
    conn.execute("UPDATE plan SET frozen_seq=1 WHERE id=?", (pid,))
    fails(conn, "UPDATE run SET state='running' WHERE id=?", (rid,))
    assert state_of(conn, rid) == "planned"


def test_completion_requires_summary(conn) -> None:
    rid, _ = add_run(conn, state="running")
    fails(conn, "UPDATE run SET state='completed' WHERE id=?", (rid,),
          "SUMMARY_REQUIRED")
    add_summary(conn, rid)
    conn.execute("UPDATE run SET state='completed' WHERE id=?", (rid,))
    assert state_of(conn, rid) == "completed"


@pytest.mark.parametrize("state", ["planned", "paused", "completed"])
def test_summary_only_for_running_run(conn, state) -> None:
    rid, _ = add_run(conn, state=state)
    with pytest.raises(sqlite3.IntegrityError) as exc:
        add_summary(conn, rid)
    assert "RUN_NOT_RUNNING" in str(exc.value)


def test_summary_is_immutable(conn) -> None:
    rid, _ = add_run(conn, state="running")
    add_summary(conn, rid)
    fails(conn, "UPDATE run_summary SET defect_count=1 WHERE run_id=?", (rid,),
          "IMMUTABLE")
    fails(conn, "DELETE FROM run_summary WHERE run_id=?", (rid,), "IMMUTABLE")


def _seed_children(c):
    rid, _ = add_run(c, state="running")
    pid = c.execute("SELECT plan_id FROM run WHERE id=?", (rid,)).fetchone()[0]
    c.execute(
        "INSERT INTO forecast (id, schema_version, plan_id, method, status, "
        "commit_seq, created_at) VALUES ('f1',1,?,'baseline','available',1,'t')",
        (pid,),
    )
    c.execute(
        "INSERT INTO forecast_value VALUES ('f1','defect_count',1.0,1.0,'count','[]')"
    )
    c.execute("INSERT INTO forecast_category VALUES ('f1',1,0.5,2.0)")
    c.execute("INSERT INTO package (run_id, package_id, release_ticks) VALUES (?,1,0)", (rid,))
    c.execute(
        "INSERT INTO interruption VALUES (?,1,1000,'conveyor_jam',10,0,10,10)", (rid,)
    )
    c.execute(
        "INSERT INTO run_event (run_id, seq, time_ticks, phase, kind) "
        "VALUES (?,1,0,'a','release_inspect')",
        (rid,),
    )
    return rid


IMMUTABLE_CASES = [
    ("UPDATE forecast SET status='unavailable'", "DELETE FROM forecast"),
    ("UPDATE forecast_value SET raw_value=2.0", "DELETE FROM forecast_value"),
    ("UPDATE forecast_category SET share=0.1", "DELETE FROM forecast_category"),
    ("UPDATE package SET release_ticks=5", "DELETE FROM package"),
    ("UPDATE interruption SET delay_ticks=1", "DELETE FROM interruption"),
    ("UPDATE run_event SET time_ticks=5", "DELETE FROM run_event"),
]


@pytest.mark.parametrize("upd,dele", IMMUTABLE_CASES)
def test_immutable_tables_reject_update_and_delete(conn, upd, dele) -> None:
    _seed_children(conn)
    fails(conn, upd, message="IMMUTABLE")
    fails(conn, dele, message="IMMUTABLE")


def test_protected_run_columns(conn) -> None:
    rid, _ = add_run(conn, state="planned")
    other_plan = add_plan(conn)
    # NULL -> value exactly once.
    conn.execute("UPDATE run SET root_seed='s', realization_hash='h' WHERE id=?", (rid,))
    fails(conn, "UPDATE run SET root_seed='x' WHERE id=?", (rid,), "IMMUTABLE")
    fails(conn, "UPDATE run SET root_seed=NULL WHERE id=?", (rid,), "IMMUTABLE")
    fails(conn, "UPDATE run SET realization_hash='x' WHERE id=?", (rid,), "IMMUTABLE")
    fails(conn, "UPDATE run SET plan_id=? WHERE id=?", (other_plan, rid), "IMMUTABLE")
    # Other columns stay writable.
    conn.execute("UPDATE run SET clock_ticks=10 WHERE id=?", (rid,))


def test_plan_edits_and_changes_allowed_while_planned(conn) -> None:
    rid, pid = add_run(conn, state="planned")
    conn.execute(
        "UPDATE plan SET basis='entered', target_values_json='{\"a\":1}' WHERE id=?",
        (pid,),
    )
    conn.execute(
        "INSERT INTO plan_change VALUES ('c1',?,1,'t','basis','baseline','entered')",
        (pid,),
    )


def test_start_sequence_freezes_then_runs(conn) -> None:
    rid, pid = add_run(conn, state="planned")
    fails(conn, "UPDATE run SET state='running' WHERE id=?", (rid,), "PLAN_NOT_FROZEN")
    conn.execute("UPDATE plan SET frozen_seq=7 WHERE id=?", (pid,))
    # Frozen while still planned: further plan edits are blocked.
    fails(conn, "UPDATE plan SET basis='entered' WHERE id=?", (pid,), "PLAN_FROZEN")
    conn.execute("UPDATE run SET state='running' WHERE id=?", (rid,))
    assert state_of(conn, rid) == "running"


def test_plan_frozen_after_start(conn) -> None:
    rid, pid = add_run(conn, state="planned")
    conn.execute("UPDATE plan SET frozen_seq=1 WHERE id=?", (pid,))
    conn.execute("UPDATE run SET state='running' WHERE id=?", (rid,))
    fails(conn, "UPDATE plan SET target_values_json='{}' WHERE id=?", (pid,), "PLAN_FROZEN")
    fails(conn, "UPDATE plan SET frozen_seq=2 WHERE id=?", (pid,), "PLAN_FROZEN")
    fails(
        conn,
        "INSERT INTO plan_change VALUES ('c2',?,1,'t','basis','a','b')",
        (pid,),
        "PLAN_FROZEN",
    )


def test_plan_frozen_in_every_non_planned_state(conn) -> None:
    for state in ("running", "paused", "completed", "cancelled", "failed"):
        if state in ("running", "paused"):
            # Only one Active_Run at a time.
            conn.execute("UPDATE run SET state='cancelled' WHERE state IN ('running','paused')")
        rid, pid = add_run(conn, state=state)
        fails(conn, "UPDATE plan SET basis='entered' WHERE id=?", (pid,), "PLAN_FROZEN")
        fails(
            conn,
            "INSERT INTO plan_change VALUES (?,?,1,'t','f','a','b')",
            (f"x{next(_counter)}", pid),
            "PLAN_FROZEN",
        )


@pytest.mark.parametrize(
    "column,value",
    [
        ("config_id", "'cfg'"),
        ("window_length", "6"),
        ("eligible_count", "9"),
        ("history_run_ids_json", "'[1]'"),
        ("forecast_fingerprint", "'z'"),
        ("initial_basis", "'entered'"),
        ("initial_target_values_json", "'{1}'"),
        ("commit_seq", "99"),
    ],
)
def test_plan_immutable_columns(conn, column, value) -> None:
    _, pid = add_run(conn, state="planned")
    if column == "config_id":
        conn.execute(
            "INSERT INTO config_snapshot VALUES ('cfg2',1,'fp2','ck','{}','1.0','t')"
        )
        value = "'cfg2'"
    fails(conn, f"UPDATE plan SET {column}={value} WHERE id=?", (pid,), "IMMUTABLE")


def test_plan_change_is_append_only(conn) -> None:
    _, pid = add_run(conn, state="planned")
    conn.execute(
        "INSERT INTO plan_change VALUES ('c1',?,1,'t','basis','a','b')", (pid,)
    )
    fails(conn, "UPDATE plan_change SET new_value='z'", message="IMMUTABLE")
    fails(conn, "DELETE FROM plan_change", message="IMMUTABLE")
    conn.execute(
        "INSERT INTO plan_change VALUES ('c2',?,2,'t','basis','b','c')", (pid,)
    )
    assert conn.execute("SELECT COUNT(*) FROM plan_change").fetchone()[0] == 2
