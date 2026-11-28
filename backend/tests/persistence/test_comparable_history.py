"""Comparable-history query and comparable_key builder (task 11.4).

Requirements 12.1, 12.4-12.9, 12.11, 11.21; DDR-16.
"""

from __future__ import annotations

import itertools
import sqlite3

import pytest

from ghostshift.engine.config import ScenarioSpec
from ghostshift.persistence.comparable import build_comparable_key
from ghostshift.persistence.migrate import migrate
from ghostshift.persistence.repositories import HistoryRepo

_n = itertools.count(1)
KEY = "key-a"


@pytest.fixture()
def conn(tmp_path):
    c = sqlite3.connect(str(tmp_path / "h.sqlite3"))
    migrate(c)
    yield c
    c.close()


def add_config(c, key) -> str:
    cid = f"cfg{next(_n)}"
    c.execute(
        "INSERT INTO config_snapshot VALUES (?,1,?,?,'{}','1.0','t')", (cid, f"fp-{cid}", key)
    )
    return cid


def add_run(c, config_id, final_state="completed", seq=None, origin="interactive") -> str:
    """Insert a running Run with a summary, then move it to ``final_state``."""
    k = next(_n)
    pid, rid = f"plan{k}", f"run{k}"
    c.execute(
        "INSERT INTO plan VALUES (?,1,?,5,0,'[]','ffp','baseline','{}','baseline','{}',1,1,'t')",
        (pid, config_id),
    )
    c.execute(
        "INSERT INTO run (id, schema_version, plan_id, config_id, origin, state, "
        "engine_version, created_at) VALUES (?,1,?,?,?,'planned','1.0','t')",
        (rid, pid, config_id, origin),
    )
    if final_state == "planned":
        return rid
    c.execute("UPDATE run SET state='running' WHERE id=?", (rid,))
    c.execute(
        "INSERT INTO run_summary VALUES (?,1,100,200,300,7,'{}',10,20,2,3,4000,0,'{}','t')",
        (rid,),
    )
    if final_state == "completed":
        c.execute("UPDATE run SET state='completed', completion_seq=? WHERE id=?", (seq, rid))
    elif final_state != "running":
        c.execute("UPDATE run SET state=? WHERE id=?", (final_state, rid))
    return rid


def history(c, key=KEY, n=5):
    return HistoryRepo(c).comparable_history(key, n)


def test_ordering_and_window(conn) -> None:
    cfg = add_config(conn, KEY)
    # Insert out of completion order so insertion order cannot explain the result.
    seqs = [5, 1, 4, 2, 7, 3, 6]
    ids = {s: add_run(conn, cfg, seq=s) for s in seqs}
    h = history(conn, n=5)
    assert h.run_ids == tuple(ids[s] for s in (3, 4, 5, 6, 7))
    assert [r["completion_seq"] for r in h.runs] == [3, 4, 5, 6, 7]
    assert h.used_count == 5
    assert h.runs[0]["t_finish_ticks"] == 200 and h.runs[0]["defect_count"] == 7


@pytest.mark.parametrize("state", ["planned", "running", "paused", "cancelled", "failed"])
def test_non_completed_states_excluded(conn, state) -> None:
    cfg = add_config(conn, KEY)
    kept = add_run(conn, cfg, seq=1)
    add_run(conn, cfg, final_state=state)
    assert history(conn).run_ids == (kept,)


def test_generated_runs_included(conn) -> None:
    cfg = add_config(conn, KEY)
    a = add_run(conn, cfg, seq=1)
    g = add_run(conn, cfg, seq=2, origin="generated")
    h = history(conn)
    assert h.run_ids == (a, g)
    assert h.runs[1]["origin"] == "generated"


def test_replay_and_whatif_rows_never_appear(conn) -> None:
    cfg = add_config(conn, KEY)
    a = add_run(conn, cfg, seq=1)
    for kind in ("what_if", "replay"):
        conn.execute(
            "INSERT INTO whatif_result VALUES (?,?,?,3,1,'{}','t')", (f"w-{kind}", a, kind)
        )
    assert history(conn).run_ids == (a,)
    assert conn.execute("SELECT COUNT(*) FROM run").fetchone()[0] == 1


def test_different_key_excluded(conn) -> None:
    mine, other = add_config(conn, KEY), add_config(conn, "key-b")
    a = add_run(conn, mine, seq=1)
    add_run(conn, other, seq=2)
    assert history(conn).run_ids == (a,)
    assert history(conn, key="key-b").used_count == 1


def test_correction_worker_count_changes_key(conn) -> None:
    k1 = build_comparable_key(ScenarioSpec(correction_workers=1), "1.0.0")
    k2 = build_comparable_key(ScenarioSpec(correction_workers=2), "1.0.0")
    assert k1 != k2
    c1, c2 = add_config(conn, k1), add_config(conn, k2)
    a = add_run(conn, c1, seq=1)
    add_run(conn, c2, seq=2)
    assert history(conn, key=k1).run_ids == (a,)


def test_key_covers_other_inputs() -> None:
    base = build_comparable_key(ScenarioSpec(), "1.0.0")
    assert base == build_comparable_key(ScenarioSpec(), "1.0.0")
    assert base != build_comparable_key(ScenarioSpec(line_operators=3), "1.0.0")
    assert base != build_comparable_key(ScenarioSpec(package_count=4000), "1.0.0")
    assert base != build_comparable_key(ScenarioSpec(line_interval_ticks=50), "1.0.0")


def test_engine_major_excludes_minor_keeps(conn) -> None:
    spec = ScenarioSpec()
    k_old = build_comparable_key(spec, "1.0.0")
    k_minor = build_comparable_key(spec, "1.4.2")
    k_major = build_comparable_key(spec, "2.0.0")
    assert k_old == k_minor
    assert k_old != k_major
    old, major = add_config(conn, k_old), add_config(conn, k_major)
    a = add_run(conn, old, seq=1)
    add_run(conn, major, seq=2)
    assert history(conn, key=k_minor).run_ids == (a,)


def test_fewer_runs_than_window_returns_all(conn) -> None:
    cfg = add_config(conn, KEY)
    ids = [add_run(conn, cfg, seq=s) for s in (1, 2, 3)]
    h = history(conn, n=20)
    assert h.run_ids == tuple(ids)
    assert h.used_count == 3
    assert history(conn, key="none", n=5).used_count == 0
