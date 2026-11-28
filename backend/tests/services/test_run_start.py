"""Run start (T2) tests (task 12.3): rejections, atomicity, persisted Timeline.

Requirements 10.7, 10.11-10.15, 11.4, 11.13, 5.2, 28.2.
"""

from __future__ import annotations

import itertools

import pytest

from ghostshift.engine.config import NORMAL_SCENARIO
from ghostshift.engine.realization import draw_realization, realization_hash
from ghostshift.engine.simulate import simulate
from ghostshift.persistence import timeline_mapping
from ghostshift.persistence.db import connect
from ghostshift.persistence.repositories import TimelineRepo
from ghostshift.services import runs as runs_mod
from ghostshift.services.plans import (
    OUTCOMES,
    ForecastPair,
    ForecastRecord,
    ForecastValue,
    PlanService,
)
from ghostshift.services.runs import RunError, RunService

_n = itertools.count(1)
SEED = 123456789012345678901234567890


class StubProvider:
    def forecast(self, history, window_length, spec):
        values = tuple(
            ForecastValue(o, 1.0, 2.0, "count" if o == "defect_count" else "minutes")
            for o in OUTCOMES
        )
        return ForecastPair(
            neural=ForecastRecord("neural", "unavailable", "insufficient_history"),
            baseline=ForecastRecord("baseline", "available", values=values),
        )


@pytest.fixture()
def conn(tmp_path):
    c = connect(tmp_path / "start.sqlite3")
    yield c
    c.close()


@pytest.fixture()
def plans(conn):
    return PlanService(conn, StubProvider())


@pytest.fixture()
def svc(conn):
    return RunService(conn, seed_source=lambda: SEED)


def count(conn, table: str) -> int:
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def state_of(conn, run_id: str) -> str:
    return conn.execute("SELECT state FROM run WHERE id=?", (run_id,)).fetchone()[0]


def complete_comparable_run(conn, config_id: str) -> str:
    k = next(_n)
    pid, rid = f"hp{k}", f"hr{k}"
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
        "INSERT INTO run_summary VALUES (?,1,100,200,300,7,'{}',10,20,2,3,4000,0,'{}','t')",
        (rid,),
    )
    seq = conn.execute("INSERT INTO ledger DEFAULT VALUES").lastrowid
    conn.execute("UPDATE run SET state='completed', completion_seq=? WHERE id=?", (seq, rid))
    return rid


def assert_no_timeline_rows(conn) -> None:
    for table in ("package", "interruption", "run_event"):
        assert count(conn, table) == 0, table


def test_happy_start_persists_timeline(conn, plans, svc) -> None:
    ids = plans.create_plan(5, "baseline")
    result = svc.start(ids["run_id"])

    real = draw_realization(SEED)
    tl = simulate(NORMAL_SCENARIO, real)
    run = conn.execute("SELECT * FROM run WHERE id=?", (ids["run_id"],)).fetchone()
    assert run["state"] == "running"
    assert run["root_seed"] == str(SEED) and isinstance(run["root_seed"], str)
    assert run["rng_details_json"]
    assert run["realization_hash"] == realization_hash(real) == result["realization_hash"]
    assert run["started_seq"] is not None

    plan = conn.execute("SELECT frozen_seq FROM plan WHERE id=?", (ids["plan_id"],)).fetchone()
    assert plan["frozen_seq"] == result["frozen_seq"] is not None

    assert count(conn, "package") == 5000
    assert count(conn, "interruption") == len(tl.interruptions)
    assert count(conn, "run_event") == len(tl.events)
    kinds = {r[0] for r in conn.execute("SELECT DISTINCT kind FROM run_event")}
    assert kinds <= set(timeline_mapping.KIND_MAP.values())
    assert len(TimelineRepo(conn).list_packages(ids["run_id"])) == 5000


def test_default_seed_source_is_128_bit() -> None:
    seeds = {runs_mod.default_seed_source() for _ in range(8)}
    assert len(seeds) == 8
    assert all(0 <= s < (1 << 128) for s in seeds)


def test_repeated_start_is_already_started(conn, plans, svc) -> None:
    ids = plans.create_plan(5, "baseline")
    svc.start(ids["run_id"])
    packages = count(conn, "package")
    with pytest.raises(RunError) as err:
        svc.start(ids["run_id"])
    assert err.value.code == "ALREADY_STARTED"
    assert count(conn, "package") == packages
    assert state_of(conn, ids["run_id"]) == "running"


def test_cancelled_run_is_illegal_transition(conn, plans, svc) -> None:
    old = plans.create_plan(5, "baseline")
    plans.refresh(old["plan_id"])  # cancels the old planned Run
    with pytest.raises(RunError) as err:
        svc.start(old["run_id"])
    assert err.value.code == "ILLEGAL_TRANSITION"
    assert_no_timeline_rows(conn)


def test_failed_run_is_illegal_transition(conn, plans, svc) -> None:
    ids = plans.create_plan(5, "baseline")
    svc.start(ids["run_id"])
    conn.execute("UPDATE run SET state='failed' WHERE id=?", (ids["run_id"],))
    with pytest.raises(RunError) as err:
        svc.start(ids["run_id"])
    assert err.value.code == "ILLEGAL_TRANSITION"


def test_second_planned_run_while_active(conn, plans, svc) -> None:
    first = plans.create_plan(5, "baseline")
    second = plans.create_plan(6, "baseline")
    svc.start(first["run_id"])
    packages = count(conn, "package")
    with pytest.raises(RunError) as err:
        svc.start(second["run_id"])
    assert err.value.code == "ACTIVE_RUN_EXISTS"
    assert count(conn, "package") == packages
    assert state_of(conn, second["run_id"]) == "planned"


def test_stale_fingerprint_rejected_without_rows(conn, plans, svc) -> None:
    ids = plans.create_plan(5, "baseline")
    config_id = conn.execute("SELECT id FROM config_snapshot").fetchone()[0]
    complete_comparable_run(conn, config_id)
    with pytest.raises(RunError) as err:
        svc.start(ids["run_id"])
    assert err.value.code == "STALE_FORECAST"
    assert_no_timeline_rows(conn)
    assert state_of(conn, ids["run_id"]) == "planned"
    row = conn.execute(
        "SELECT root_seed, realization_hash FROM run WHERE id=?", (ids["run_id"],)
    ).fetchone()
    assert tuple(row) == (None, None)
    assert conn.execute(
        "SELECT frozen_seq FROM plan WHERE id=?", (ids["plan_id"],)
    ).fetchone()[0] is None


def test_unknown_run(svc) -> None:
    with pytest.raises(RunError) as err:
        svc.start("missing")
    assert err.value.code == "RUN_NOT_FOUND"


def test_failure_after_package_insert_rolls_back(conn, plans, svc, monkeypatch) -> None:
    ids = plans.create_plan(5, "baseline")

    def boom(self, rows):
        raise RuntimeError("injected")

    monkeypatch.setattr(runs_mod.TimelineRepo, "insert_interruptions", boom)
    with pytest.raises(RuntimeError, match="injected"):
        svc.start(ids["run_id"])
    assert_no_timeline_rows(conn)
    assert state_of(conn, ids["run_id"]) == "planned"
    assert conn.execute(
        "SELECT frozen_seq FROM plan WHERE id=?", (ids["plan_id"],)
    ).fetchone()[0] is None
    row = conn.execute(
        "SELECT root_seed, realization_hash FROM run WHERE id=?", (ids["run_id"],)
    ).fetchone()
    assert tuple(row) == (None, None)
