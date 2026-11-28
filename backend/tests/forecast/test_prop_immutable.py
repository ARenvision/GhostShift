# Feature: ghostshift-production-intelligence, Property 22: Saved predictions are immutable
"""Property 22 (task 13.14). Validates: Requirements 15.1, 15.2."""

from __future__ import annotations

import itertools
import json
import sqlite3
import tempfile
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from ghostshift.forecast.evaluate import evaluate
from ghostshift.forecast.provider import RealForecastProvider
from ghostshift.forecast.walkforward import walk_forward_from_db
from ghostshift.persistence.db import connect
from ghostshift.services import plans as plans_mod
from ghostshift.services.plans import PlanService

_n = itertools.count(1)
ENTERED = {o: 1.0 for o in plans_mod.OUTCOMES}
OPS = ("add_run", "create_plan", "refresh", "evaluate", "walk_forward")


def _add_run(conn: sqlite3.Connection, config_id: str, k: int) -> None:
    i = next(_n)
    pid, rid = f"ip{i}", f"ir{i}"
    conn.execute(
        "INSERT INTO plan VALUES (?,1,?,5,0,'[]','ffp','baseline','{}','baseline','{}',1,1,'t')",
        (pid, config_id),
    )
    conn.execute(
        "INSERT INTO run (id, schema_version, plan_id, config_id, origin, state, "
        "engine_version, created_at) VALUES (?,1,?,?,'interactive','planned','1.0.0','t')",
        (rid, pid, config_id),
    )
    conn.execute("UPDATE run SET state='running' WHERE id=?", (rid,))
    conn.execute(
        "INSERT INTO run_summary VALUES (?,1,?,?,?,?,?,?,?,2,3,4000,0,'{}','t')",
        (
            rid, 240000, 600 * (420 + 3 * k % 7), 600 * (300 + 17 * k % 40),
            120 + (11 * k) % 40, json.dumps({"1": 5 + k, "2": 3, "5": 2}),
            600 * (k % 4), 600 * (2 + k % 3),
        ),
    )
    seq = conn.execute("INSERT INTO ledger DEFAULT VALUES").lastrowid
    conn.execute("UPDATE run SET state='completed', completion_seq=? WHERE id=?", (seq, rid))


def _archive(conn: sqlite3.Connection, plan_id: str) -> list:
    out = []
    for f in conn.execute(
        "SELECT * FROM forecast WHERE plan_id=? ORDER BY id", (plan_id,)
    ).fetchall():
        out.append((
            tuple(f),
            [tuple(r) for r in conn.execute(
                "SELECT * FROM forecast_value WHERE forecast_id=? ORDER BY outcome", (f["id"],))],
            [tuple(r) for r in conn.execute(
                "SELECT * FROM forecast_category WHERE forecast_id=? ORDER BY category",
                (f["id"],))],
        ))
    return out


@settings(max_examples=25, deadline=None, database=None)
@given(st.lists(st.sampled_from(OPS), min_size=1, max_size=12))
def test_saved_predictions_are_immutable(ops: list[str]) -> None:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        conn = connect(Path(tmp) / "p22.sqlite3")
        try:
            svc = PlanService(conn, RealForecastProvider())
            key = svc._comparable_key
            first = svc.create_plan(5, "entered", ENTERED)
            plan_ids = [first["plan_id"]]
            latest_planned = first["plan_id"]
            snapshots = {first["plan_id"]: _archive(conn, first["plan_id"])}
            cfg = conn.execute("SELECT id FROM config_snapshot").fetchone()[0]
            k = 0

            for op in ops:
                if op == "add_run":
                    _add_run(conn, cfg, k)
                    k += 1
                elif op == "create_plan":
                    ids = svc.create_plan(5, "entered", ENTERED)
                    plan_ids.append(ids["plan_id"])
                    latest_planned = ids["plan_id"]
                    snapshots[ids["plan_id"]] = _archive(conn, ids["plan_id"])
                elif op == "refresh":
                    ids = svc.refresh(latest_planned)
                    plan_ids.append(ids["plan_id"])
                    latest_planned = ids["plan_id"]
                    snapshots[ids["plan_id"]] = _archive(conn, ids["plan_id"])
                elif op == "evaluate":
                    evaluate(conn)
                else:
                    walk_forward_from_db(conn, key, 5)

                for pid, before in snapshots.items():
                    assert _archive(conn, pid) == before

            # Row-level triggers fire only when a row exists; forecast always has rows.
            assert conn.execute("SELECT COUNT(*) FROM forecast").fetchone()[0] >= 2
            for table in ("forecast", "forecast_value", "forecast_category"):
                if conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0:
                    continue
                for sql in (f"UPDATE {table} SET rowid = rowid", f"DELETE FROM {table}"):
                    with pytest.raises(sqlite3.DatabaseError, match="IMMUTABLE"):
                        conn.execute(sql)
            for pid, before in snapshots.items():
                assert _archive(conn, pid) == before
        finally:
            conn.close()
