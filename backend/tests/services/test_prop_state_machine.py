"""Property 13 (task 12.12): the Run state machine against a model of the transition table.

Validates Requirements 11.1, 11.2, 11.3, 11.4, 11.5, 11.9, 10.15, 20.20, 20.21.

Staleness approach: a pool of three plans is created up front while nothing is
completed, so all three Runs are ``planned`` and fresh. A completion adds a Run to the
comparable history, which makes every other planned Plan stale. From then on a start of
a planned Run may legitimately be rejected with STALE_FORECAST (state unchanged), so the
model accepts either "running" or STALE_FORECAST for that case, and only after at least
one completion has happened. Nothing else is allowed to deviate from the model.
"""

from __future__ import annotations

import tempfile

import pytest
from hypothesis import settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from ghostshift.persistence.db import connect
from ghostshift.services.completion import SCHEMA_VERSION  # noqa: F401  (import check)
from ghostshift.services.plans import (
    OUTCOMES,
    ForecastPair,
    ForecastRecord,
    ForecastValue,
    PlanService,
)
from ghostshift.services.recovery import recover_on_startup
from ghostshift.services.runs import (
    ActiveRunExists,
    AlreadyStarted,
    IllegalTransition,
    RunService,
    StaleForecast,
)

# Feature: ghostshift-production-intelligence, Property 13: Run state machine

POOL = 3
ACTIVE = ("running", "paused")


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


class RunStateMachine(RuleBasedStateMachine):
    def __init__(self) -> None:
        super().__init__()
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.conn = connect(f"{self._tmp.name}/p13.sqlite3")
        plans = PlanService(self.conn, StubProvider())
        self.run_ids = [plans.create_plan(5, "baseline")["run_id"] for _ in range(POOL)]
        self.runs = RunService(self.conn, seed_source=lambda: 7)
        self.model = {rid: "planned" for rid in self.run_ids}
        self.completed_once = False

    def teardown(self) -> None:
        try:
            self.conn.close()
        finally:
            self._tmp.cleanup()

    # ---------------------------------------------------------------- helpers

    def _state(self, rid: str) -> str:
        return self.conn.execute("SELECT state FROM run WHERE id=?", (rid,)).fetchone()[0]

    def _expect_rejected(self, call, rid: str, exc_type, code: str) -> None:
        before = dict(self.model)
        with pytest.raises(exc_type) as info:
            call(rid)
        assert info.value.code == code
        assert self._state(rid) == before[rid]
        assert self.model == before

    def _others_active(self, rid: str) -> bool:
        return any(s in ACTIVE for r, s in self.model.items() if r != rid)

    # ------------------------------------------------------------------ rules

    @rule(i=st.integers(0, POOL - 1))
    def start(self, i: int) -> None:
        rid = self.run_ids[i]
        state = self.model[rid]
        if state in ("running", "paused", "completed"):
            self._expect_rejected(self.runs.start, rid, AlreadyStarted, "ALREADY_STARTED")
        elif state in ("cancelled", "failed"):
            self._expect_rejected(self.runs.start, rid, IllegalTransition, "ILLEGAL_TRANSITION")
        elif self._others_active(rid):
            self._expect_rejected(self.runs.start, rid, ActiveRunExists, "ACTIVE_RUN_EXISTS")
        else:
            try:
                self.runs.start(rid)
            except StaleForecast:
                assert self.completed_once, "STALE_FORECAST without any completion"
                assert self._state(rid) == "planned"
                return
            assert self._state(rid) == "running"
            self.model[rid] = "running"

    @rule(i=st.integers(0, POOL - 1))
    def pause(self, i: int) -> None:
        rid = self.run_ids[i]
        if self.model[rid] == "running":
            self.runs.pause(rid)
            assert self._state(rid) == "paused"
            self.model[rid] = "paused"
        else:
            self._expect_rejected(self.runs.pause, rid, IllegalTransition, "ILLEGAL_TRANSITION")

    @rule(i=st.integers(0, POOL - 1))
    def resume(self, i: int) -> None:
        rid = self.run_ids[i]
        if self.model[rid] == "paused":
            self.runs.resume(rid)
            assert self._state(rid) == "running"
            self.model[rid] = "running"
        else:
            self._expect_rejected(self.runs.resume, rid, IllegalTransition, "ILLEGAL_TRANSITION")

    @rule(i=st.integers(0, POOL - 1))
    def cancel(self, i: int) -> None:
        rid = self.run_ids[i]
        if self.model[rid] in ("planned", "running", "paused"):
            self.runs.cancel(rid)
            assert self._state(rid) == "cancelled"
            self.model[rid] = "cancelled"
        else:
            self._expect_rejected(self.runs.cancel, rid, IllegalTransition, "ILLEGAL_TRANSITION")

    def _complete_like(self, i: int, call) -> None:
        rid = self.run_ids[i]
        state = self.model[rid]
        if state == "running":
            call(rid)
            assert self._state(rid) == "completed"
            self.model[rid] = "completed"
            self.completed_once = True
        elif state == "completed":
            call(rid)  # idempotent repeat: no transition, state unchanged
            assert self._state(rid) == "completed"
        else:
            self._expect_rejected(call, rid, IllegalTransition, "ILLEGAL_TRANSITION")

    @rule(i=st.integers(0, POOL - 1))
    def complete(self, i: int) -> None:
        self._complete_like(i, self.runs.complete)

    @rule(i=st.integers(0, POOL - 1))
    def finish(self, i: int) -> None:
        self._complete_like(i, self.runs.finish)

    @rule()
    def recover(self) -> None:
        outcomes = dict(recover_on_startup(self.conn))
        expected = {r for r, s in self.model.items() if s == "running"}
        assert set(outcomes) == expected
        for rid, result in outcomes.items():
            assert result in ("paused", "failed")
            self.model[rid] = result
        for rid in self.run_ids:
            assert self._state(rid) == self.model[rid]

    # -------------------------------------------------------------- invariants

    @invariant()
    def db_matches_model(self) -> None:
        for rid in self.run_ids:
            assert self._state(rid) == self.model[rid]

    @invariant()
    def at_most_one_active(self) -> None:
        n = self.conn.execute(
            "SELECT COUNT(*) FROM run WHERE state IN ('running','paused')"
        ).fetchone()[0]
        assert n <= 1

    @invariant()
    def no_open_transaction(self) -> None:
        assert not self.conn.in_transaction


RunStateMachine.TestCase.settings = settings(
    max_examples=25, stateful_step_count=12, deadline=None, database=None
)
TestRunStateMachine = RunStateMachine.TestCase
