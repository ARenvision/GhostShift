"""Property 29 and fixture F16 (task 12.11): plan freeze and atomic rejection.

Validates Requirements 10.3, 10.11, 28.1, 28.2, 28.3, 20.30.
"""

from __future__ import annotations

import json
import tempfile
import threading
from contextlib import contextmanager

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from ghostshift.persistence.db import connect
from ghostshift.services.plans import (
    OUTCOMES,
    ForecastPair,
    ForecastRecord,
    ForecastValue,
    PlanFrozen,
    PlanService,
)
from ghostshift.services.runs import RunService

# Feature: ghostshift-production-intelligence, Property 29: Plan freeze and atomic rejection

TABLES = ("plan", "plan_change", "forecast", "forecast_value")
BASELINE_TARGET = {o: 2.0 for o in OUTCOMES}


class InjectedFault(Exception):
    pass


class FaultyConnection:
    """Proxy that raises on the Nth execute/executemany call, then never again."""

    _own = ("_real", "_limit", "calls", "fired")

    def __init__(self, real, fail_at) -> None:
        object.__setattr__(self, "_real", real)
        object.__setattr__(self, "_limit", fail_at)
        object.__setattr__(self, "calls", 0)
        object.__setattr__(self, "fired", False)

    def _tick(self, sql) -> None:
        if self.fired:
            return
        object.__setattr__(self, "calls", self.calls + 1)
        if self._limit is not None and self.calls >= self._limit:
            object.__setattr__(self, "fired", True)
            raise InjectedFault(f"fault at statement {self.calls}: {sql}")

    def execute(self, sql, *args, **kwargs):
        self._tick(" ".join(str(sql).split()).upper())
        return self._real.execute(sql, *args, **kwargs)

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


def snapshot(conn) -> dict[str, list[tuple]]:
    return {
        t: [tuple(r) for r in conn.execute(f"SELECT * FROM {t} ORDER BY 1, 2").fetchall()]
        for t in TABLES
    }


def plan_row(conn, plan_id):
    return tuple(conn.execute("SELECT * FROM plan WHERE id=?", (plan_id,)).fetchone())


def count(conn, table) -> int:
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


@contextmanager
def fresh_db():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        path = f"{d}/p29.sqlite3"
        conn = connect(path)
        try:
            yield path, conn
        finally:
            conn.close()


# ------------------------------------------------------------ interleavings

entered_values = st.fixed_dictionaries(
    {o: st.floats(min_value=0, max_value=1000, allow_nan=False, allow_infinity=False)
     for o in OUTCOMES}
)
edit_strategy = st.one_of(
    st.tuples(st.just("entered"), entered_values),
    st.tuples(st.just("baseline"), st.none()),
)


@settings(max_examples=30, deadline=None, database=None)
@given(
    edits=st.lists(edit_strategy, min_size=1, max_size=6),
    start_at=st.integers(min_value=0, max_value=6),
)
def test_interleaved_edits_and_start(edits, start_at):
    start_at = min(start_at, len(edits))
    with fresh_db() as (_path, conn):
        svc = PlanService(conn, StubProvider())
        ids = svc.create_plan(5, "baseline")
        plan_id = ids["plan_id"]
        initial = plan_row(conn, plan_id)
        model_basis, model_target = "baseline", dict(BASELINE_TARGET)
        frozen_target = None
        frozen_snapshot = None

        def do_edit(kind, values):
            if kind == "entered":
                return svc.edit_targets(plan_id, target_values=values)
            return svc.edit_targets(plan_id, basis="baseline")

        for i, (kind, values) in enumerate(edits):
            if i == start_at:
                RunService(conn, seed_source=lambda: 7).start(ids["run_id"])
                frozen_snapshot = snapshot(conn)
                frozen_target = json.loads(
                    conn.execute("SELECT target_values_json FROM plan WHERE id=?",
                                 (plan_id,)).fetchone()[0])
            if frozen_snapshot is None:
                new_target = values if kind == "entered" else dict(BASELINE_TARGET)
                expected = int(kind != model_basis) + int(new_target != model_target)
                before = count(conn, "plan_change")
                result = do_edit(kind, values)
                assert len(result["changes"]) == expected
                assert count(conn, "plan_change") == before + expected
                model_basis, model_target = kind, new_target
            else:
                with pytest.raises(PlanFrozen):
                    do_edit(kind, values)
                assert snapshot(conn) == frozen_snapshot
                assert not conn.in_transaction
        if start_at >= len(edits):
            RunService(conn, seed_source=lambda: 7).start(ids["run_id"])
            frozen_target = json.loads(
                conn.execute("SELECT target_values_json FROM plan WHERE id=?",
                             (plan_id,)).fetchone()[0])
            with pytest.raises(PlanFrozen):
                svc.edit_targets(plan_id, basis="baseline")

        final = plan_row(conn, plan_id)
        cols = [r[1] for r in conn.execute("PRAGMA table_info(plan)")]
        for name in ("initial_basis", "initial_target_values_json"):
            assert final[cols.index(name)] == initial[cols.index(name)]
        assert frozen_target == model_target
        assert final[cols.index("basis")] == model_basis


# ---------------------------------------------------------------- F16 race


def test_f16_edit_start_race():
    reps = 25
    edit_first = start_first = 0
    for rep in range(reps):
        with fresh_db() as (path, conn):
            ids = PlanService(conn, StubProvider()).create_plan(5, "baseline")
            plan_id, run_id = ids["plan_id"], ids["run_id"]
            pre = snapshot(conn)
            pre_plan = plan_row(conn, plan_id)
            entered = {o: 100.0 + rep + i for i, o in enumerate(OUTCOMES)}
            barrier = threading.Barrier(2, timeout=30)
            out: dict[str, object] = {}

            def run_edit():
                c = connect(path)
                try:
                    svc = PlanService(c, StubProvider())
                    barrier.wait()
                    try:
                        out["edit"] = svc.edit_targets(plan_id, target_values=entered)
                    except BaseException as exc:  # noqa: BLE001
                        out["edit"] = exc
                finally:
                    c.close()

            def run_start():
                c = connect(path)
                try:
                    svc = RunService(c, seed_source=lambda: 11)
                    barrier.wait()
                    try:
                        out["start"] = svc.start(run_id)
                    except BaseException as exc:  # noqa: BLE001
                        out["start"] = exc
                finally:
                    c.close()

            ta = threading.Thread(target=run_edit)
            tb = threading.Thread(target=run_start)
            ta.start(); tb.start()
            ta.join(60); tb.join(60)
            assert not ta.is_alive() and not tb.is_alive()

            start_res, edit_res = out["start"], out["edit"]
            assert isinstance(start_res, dict), f"start failed: {start_res!r}"
            post = snapshot(conn)
            post_plan = plan_row(conn, plan_id)
            cols = [r[1] for r in conn.execute("PRAGMA table_info(plan)")]
            fz = cols.index("frozen_seq")
            assert post_plan[fz] is not None

            if isinstance(edit_res, dict):  # (a) edit then start
                edit_first += 1
                assert edit_res["changes"] == ["basis", "target_values"]
                assert count(conn, "plan_change") == 2
                assert json.loads(post_plan[cols.index("target_values_json")]) == entered
                assert post_plan[cols.index("basis")] == "entered"
                assert post["forecast"] == pre["forecast"]
                assert post["forecast_value"] == pre["forecast_value"]
            else:  # (b) start then rejected edit
                assert isinstance(edit_res, PlanFrozen), f"unexpected edit outcome: {edit_res!r}"
                start_first += 1
                assert post["plan_change"] == pre["plan_change"] == []
                assert post["forecast"] == pre["forecast"]
                assert post["forecast_value"] == pre["forecast_value"]
                masked = lambda r: tuple(v for i, v in enumerate(r) if i != fz)  # noqa: E731
                assert masked(post_plan) == masked(pre_plan)
            assert not conn.in_transaction
    print(f"F16 outcomes over {reps} repetitions: edit_then_start={edit_first} "
          f"start_then_rejected_edit={start_first}")
    assert edit_first + start_first == reps


# -------------------------------------------------------- fault in the edit


def test_fault_inside_edit_transaction_leaves_nothing_partial():
    entered = {o: 55.5 for o in OUTCOMES}
    fired_any = False
    for n in range(1, 200):
        with fresh_db() as (_path, conn):
            ids = PlanService(conn, StubProvider()).create_plan(5, "baseline")
            before = snapshot(conn)
            plan_before = plan_row(conn, ids["plan_id"])
            ledger_before = count(conn, "ledger")
            proxy = FaultyConnection(conn, n)
            try:
                PlanService(proxy, StubProvider()).edit_targets(
                    ids["plan_id"], target_values=entered)
            except InjectedFault:
                fired_any = True
                assert not conn.in_transaction
                assert snapshot(conn) == before
                assert plan_row(conn, ids["plan_id"]) == plan_before
                assert count(conn, "plan_change") == 0
                assert count(conn, "ledger") == ledger_before
                continue
            assert not conn.in_transaction
            assert count(conn, "plan_change") == 2
            break
    else:
        pytest.fail("fault never stopped firing")
    assert fired_any
