"""Property 16 tests (task 12.10): forecast commit precedes realization.

Validates Requirements 10.4-10.7, 10.9, 10.10, 11.20, 20.13.

Fault injection: a connection proxy forwards to the real sqlite3 connection and
raises ``InjectedFault`` on the Nth ``execute``/``executemany`` call. The proxy
tracks the actual transaction boundary: ``write_committed`` becomes True only
after a ``COMMIT`` of a ``BEGIN IMMEDIATE`` transaction has been forwarded and
returned. A fault before that point must leave the original state intact
(rollback). A fault after it must leave the committed outcome complete and
consistent. No statement number is hard-coded.
"""

from __future__ import annotations

import json
import tempfile
from contextlib import contextmanager

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from ghostshift.engine.config import NORMAL_SCENARIO
from ghostshift.persistence.comparable import build_comparable_key
from ghostshift.persistence.db import connect
from ghostshift.persistence.repositories import HistoryRepo
from ghostshift.services.completion import complete_run
from ghostshift.services.plans import (
    ENGINE_VERSION,
    OUTCOMES,
    ForecastPair,
    ForecastRecord,
    ForecastValue,
    PlanService,
)
from ghostshift.services.runs import RunService

# Feature: ghostshift-production-intelligence, Property 16: Forecast commit precedes realization


class InjectedFault(Exception):
    pass


class FaultyConnection:
    """Proxy that forwards to sqlite3 and raises on the Nth execute/executemany call.

    After the fault has fired it never raises again, so the ROLLBACK issued by
    ``unit_of_work`` goes through. ``write_committed`` records whether a write
    transaction's COMMIT actually succeeded before the fault.
    """

    _own = (
        "_real", "_limit", "calls", "fired", "_txn_kind",
        "write_committed", "commit_index", "failed_sql",
    )

    def __init__(self, real, fail_at: int | None) -> None:
        object.__setattr__(self, "_real", real)
        object.__setattr__(self, "_limit", fail_at)
        object.__setattr__(self, "calls", 0)
        object.__setattr__(self, "fired", False)
        object.__setattr__(self, "_txn_kind", None)
        object.__setattr__(self, "write_committed", False)
        object.__setattr__(self, "commit_index", None)
        object.__setattr__(self, "failed_sql", None)

    def _tick(self, sql: str) -> None:
        if self.fired:
            return
        object.__setattr__(self, "calls", self.calls + 1)
        if self._limit is not None and self.calls >= self._limit:
            object.__setattr__(self, "fired", True)
            object.__setattr__(self, "failed_sql", sql)
            raise InjectedFault(f"fault at statement {self.calls}: {sql}")

    def execute(self, sql, *args, **kwargs):
        norm = " ".join(str(sql).split()).upper()
        self._tick(norm)
        result = self._real.execute(sql, *args, **kwargs)
        if norm == "BEGIN IMMEDIATE":
            object.__setattr__(self, "_txn_kind", "write")
        elif norm == "BEGIN":
            object.__setattr__(self, "_txn_kind", "read")
        elif norm == "COMMIT":
            if self._txn_kind == "write" and not self.write_committed:
                object.__setattr__(self, "write_committed", True)
                object.__setattr__(self, "commit_index", self.calls)
            object.__setattr__(self, "_txn_kind", None)
        elif norm == "ROLLBACK":
            object.__setattr__(self, "_txn_kind", None)
        return result

    def executemany(self, sql, *args, **kwargs):
        self._tick(" ".join(str(sql).split()).upper())
        return self._real.executemany(sql, *args, **kwargs)

    def __getattr__(self, name):
        return getattr(self._real, name)

    def __setattr__(self, name, value) -> None:
        if name in self._own:
            object.__setattr__(self, name, value)
        else:
            setattr(self._real, name, value)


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


def count(conn, table: str) -> int:
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


@contextmanager
def real_conn():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        conn = connect(f"{d}/p16.sqlite3")
        try:
            yield conn
        finally:
            conn.close()


def new_plan(conn) -> dict:
    return PlanService(conn, StubProvider()).create_plan(5, "baseline")


def history_ids(conn) -> tuple[str, ...]:
    key = build_comparable_key(NORMAL_SCENARIO, ENGINE_VERSION)
    return HistoryRepo(conn).comparable_history(key, 20).run_ids


def rows(conn, table: str) -> list[tuple]:
    return [tuple(r) for r in conn.execute(f"SELECT * FROM {table} ORDER BY 1")]


# ------------------------------------------------------- committed outcomes


def assert_t1_committed(conn) -> None:
    assert count(conn, "plan") == 1
    assert count(conn, "forecast") == 2
    assert count(conn, "run") == 1
    assert conn.execute("SELECT state FROM run").fetchone()[0] == "planned"
    for table in ("package", "interruption", "run_event"):
        assert count(conn, table) == 0, table
    assert conn.execute("SELECT root_seed FROM run").fetchone()[0] is None


def assert_t2_committed(conn, run_id: str, seed: int) -> None:
    run = conn.execute("SELECT * FROM run WHERE id=?", (run_id,)).fetchone()
    assert run["state"] == "running"
    assert run["root_seed"] == str(seed)
    plan_seq = conn.execute("SELECT commit_seq FROM plan").fetchone()[0]
    assert plan_seq < run["started_seq"]
    forecast_seqs = [r[0] for r in conn.execute("SELECT commit_seq FROM forecast")]
    assert len(forecast_seqs) == 2
    assert all(s < run["started_seq"] for s in forecast_seqs)
    assert count(conn, "package") == 5000
    assert run_id not in history_ids(conn)


def assert_t3_committed(conn, run_id: str) -> None:
    run = conn.execute("SELECT * FROM run WHERE id=?", (run_id,)).fetchone()
    assert run["state"] == "completed"
    assert run["completion_seq"] is not None
    assert run["completion_seq"] > run["started_seq"]
    summaries = conn.execute(
        "SELECT * FROM run_summary WHERE run_id=?", (run_id,)
    ).fetchall()
    assert len(summaries) == 1
    assert count(conn, "run_summary") == 1
    assert conn.execute(
        "SELECT COUNT(*) FROM staffing_analysis WHERE run_id=?", (run_id,)
    ).fetchone()[0] == 1
    s = summaries[0]
    assert s["t_finish_ticks"] >= s["t_line_ticks"]
    totals = json.loads(s["category_totals_json"])
    assert sum(totals.values()) == s["defect_count"]
    affected = conn.execute(
        "SELECT COUNT(*) FROM package WHERE run_id=? AND category IS NOT NULL", (run_id,)
    ).fetchone()[0]
    assert affected == s["defect_count"]
    assert history_ids(conn) == (run_id,)


def assert_completion_idempotent(conn, run_id: str) -> None:
    ledger = count(conn, "ledger")
    before = (rows(conn, "run"), rows(conn, "run_summary"), rows(conn, "staffing_analysis"))
    stored = conn.execute("SELECT * FROM run_summary WHERE run_id=?", (run_id,)).fetchone()
    again = complete_run(conn, run_id)
    assert tuple(again) == tuple(stored)
    assert count(conn, "ledger") == ledger
    after = (rows(conn, "run"), rows(conn, "run_summary"), rows(conn, "staffing_analysis"))
    assert after == before
    assert not conn.in_transaction


# ------------------------------------------------------------------ stages
# Each stage returns "none" (no fault fired), "pre" (fault before the write
# COMMIT succeeded) or "post" (fault after it).


def stage_t1(conn, fail_at, seed) -> str:
    proxy = FaultyConnection(conn, fail_at)
    try:
        PlanService(proxy, StubProvider()).create_plan(5, "baseline")
    except InjectedFault:
        assert not conn.in_transaction
        if not proxy.write_committed:
            for table in ("plan", "forecast", "forecast_value", "run", "config_snapshot",
                          "ledger"):
                assert count(conn, table) == 0, table
            return "pre"
        assert_t1_committed(conn)
        return "post"
    assert_t1_committed(conn)
    return "none"


def stage_t2(conn, fail_at, seed) -> str:
    ids = new_plan(conn)
    run_id = ids["run_id"]
    proxy = FaultyConnection(conn, fail_at)
    try:
        RunService(proxy, seed_source=lambda: seed).start(run_id)
    except InjectedFault:
        assert not conn.in_transaction
        if not proxy.write_committed:
            run = conn.execute("SELECT * FROM run WHERE id=?", (run_id,)).fetchone()
            assert run["state"] == "planned"
            assert run["root_seed"] is None
            assert run["started_seq"] is None
            assert run["realization_hash"] is None
            for table in ("package", "interruption", "run_event"):
                assert count(conn, table) == 0, table
            assert conn.execute(
                "SELECT frozen_seq FROM plan WHERE id=?", (ids["plan_id"],)
            ).fetchone()[0] is None
            return "pre"
        assert_t2_committed(conn, run_id, seed)
        return "post"
    assert_t2_committed(conn, run_id, seed)
    return "none"


def stage_t3(conn, fail_at, seed) -> str:
    ids = new_plan(conn)
    run_id = ids["run_id"]
    RunService(conn, seed_source=lambda: seed).start(run_id)
    proxy = FaultyConnection(conn, fail_at)
    try:
        complete_run(proxy, run_id)
    except InjectedFault:
        assert not conn.in_transaction
        if not proxy.write_committed:
            run = conn.execute("SELECT * FROM run WHERE id=?", (run_id,)).fetchone()
            assert run["state"] == "running"
            assert run["completion_seq"] is None
            assert count(conn, "run_summary") == 0
            assert count(conn, "staffing_analysis") == 0
            assert run_id not in history_ids(conn)
            return "pre"
        assert_t3_committed(conn, run_id)
        assert_completion_idempotent(conn, run_id)
        return "post"
    assert_t3_committed(conn, run_id)
    assert_completion_idempotent(conn, run_id)
    return "none"


STAGES = {"T1": stage_t1, "T2": stage_t2, "T3": stage_t3}


# ------------------------------------------------------------------- tests


@settings(max_examples=30, deadline=None, database=None)
@given(
    stage=st.sampled_from(sorted(STAGES)),
    fail_at=st.one_of(st.none(), st.integers(min_value=1, max_value=40)),
    seed=st.integers(min_value=0, max_value=(1 << 128) - 1),
)
def test_fault_injection_is_all_or_nothing(stage, fail_at, seed):
    with real_conn() as conn:
        STAGES[stage](conn, fail_at, seed)


@pytest.mark.parametrize("stage", sorted(STAGES))
def test_every_fault_point_is_all_or_nothing(stage):
    """Sweep N = 1, 2, ... until a run completes without the fault firing."""
    outcomes = []
    for n in range(1, 200):
        with real_conn() as conn:
            outcome = STAGES[stage](conn, n, 42)
        if outcome == "none":
            break
        outcomes.append(outcome)
    else:
        pytest.fail("fault never stopped firing")
    assert outcomes, "no fault fired"
    assert "pre" in outcomes
    if stage == "T3":
        # complete_run reads the summary after its write COMMIT, so both sides
        # of the boundary are exercised.
        assert "post" in outcomes


def test_t3_post_commit_summary_read_failure():
    """A fault on the first statement after the successful write COMMIT.

    The commit index is measured by a counting pass (no fault) on an identical
    fresh database: same seed, same plan creation, so the statement sequence is
    the same. No statement number is hard-coded.
    """
    seed = 42
    with real_conn() as dry:
        run_id = new_plan(dry)["run_id"]
        RunService(dry, seed_source=lambda: seed).start(run_id)
        counter = FaultyConnection(dry, None)
        complete_run(counter, run_id)
        assert counter.write_committed
        commit_index = counter.commit_index
    assert commit_index is not None

    with real_conn() as conn:
        run_id = new_plan(conn)["run_id"]
        RunService(conn, seed_source=lambda: seed).start(run_id)
        proxy = FaultyConnection(conn, commit_index + 1)
        with pytest.raises(InjectedFault):
            complete_run(proxy, run_id)
        assert proxy.fired
        assert proxy.write_committed
        assert "RUN_SUMMARY" in proxy.failed_sql
        assert not conn.in_transaction
        assert_t3_committed(conn, run_id)
        assert_completion_idempotent(conn, run_id)
