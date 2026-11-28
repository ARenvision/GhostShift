"""Plan creation (T1), Forecast_Fingerprint, staleness, and refresh (task 12.1).

Requirements 10.4-10.7, 10.9, 10.10, 11.20; DDR-16. The Realization is not
generated here: ``create_plan`` commits the configuration snapshot, the Plan,
both forecasts (or their unavailability reasons), and a ``planned`` Run in one
``BEGIN IMMEDIATE`` transaction.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping, Protocol, Sequence

from ghostshift.engine.config import NORMAL_SCENARIO, ScenarioSpec
from ghostshift.persistence.comparable import build_comparable_key
from ghostshift.persistence.db import next_seq, unit_of_work
from ghostshift.persistence.repositories import (
    ConfigRepo,
    ForecastRepo,
    HistoryRepo,
    PlanRepo,
    RunRepo,
)

ENGINE_VERSION = "1.0.0"
ROW_SCHEMA_VERSION = 1
MIN_WINDOW = 5
MAX_WINDOW = 20
BASES = ("neural", "baseline", "entered")
OUTCOMES = (
    "defect_count", "correction_effort_min", "full_stop_min", "slowdown_loss_min", "finish_min",
)


class PlanError(Exception):
    """A plan request that cannot be satisfied. ``code`` is a stable identifier."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(f"{code}: {message}" if message else code)
        self.code = code


class PlanFrozen(PlanError):
    """The Plan's Run is not ``planned``; target edits are rejected (DDR-14, 28.1)."""

    def __init__(self, message: str = "") -> None:
        super().__init__("PLAN_FROZEN", message)


@dataclass(frozen=True)
class ForecastValue:
    outcome: str
    raw_value: float
    adjusted_value: float
    unit: str  # 'count' or 'minutes'
    adjustments: tuple[Mapping[str, Any], ...] = ()


@dataclass(frozen=True)
class ForecastCategory:
    category: int
    share: float
    expected_count: float


@dataclass(frozen=True)
class ForecastRecord:
    method: str  # 'neural' or 'baseline'
    status: str  # 'available' or 'unavailable'
    unavailable_reason: str | None = None
    values: tuple[ForecastValue, ...] = ()
    categories: tuple[ForecastCategory, ...] = ()
    warnings: tuple[str, ...] = ()
    fallback_identity: str | None = None
    model_params: Mapping[str, Any] | None = None
    scaling: Mapping[str, Any] | None = None
    training_run_ids: tuple[str, ...] = ()
    library_versions: Mapping[str, Any] | None = None
    training_example_count: int | None = None

    def __post_init__(self) -> None:
        if self.method not in ("neural", "baseline"):
            raise ValueError(f"unknown forecast method {self.method!r}")
        if self.status not in ("available", "unavailable"):
            raise ValueError(f"unknown forecast status {self.status!r}")
        if self.status == "unavailable" and not self.unavailable_reason:
            raise ValueError("an unavailable forecast needs a reason")

    def target_values(self) -> dict[str, float]:
        return {v.outcome: v.adjusted_value for v in self.values}


@dataclass(frozen=True)
class ForecastPair:
    neural: ForecastRecord
    baseline: ForecastRecord


class ForecastProvider(Protocol):
    """Produces both forecasts from eligible history summaries (oldest first).

    The real Forecaster is wired in task 13.6.
    """

    def forecast(
        self, history: Sequence[Mapping[str, Any]], window_length: int, spec: ScenarioSpec
    ) -> ForecastPair: ...


# ---------------------------------------------------------------- fingerprints


def _canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def forecast_fingerprint(
    config_fingerprint: str, window_length: int, history_run_ids: Sequence[str]
) -> str:
    """sha256 of the canonical JSON of the configuration, window, and ordered IDs."""
    payload = {
        "config_fingerprint": config_fingerprint,
        "window_length": window_length,
        "history_run_ids": list(history_run_ids),
    }
    return hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()


def config_payload(spec: ScenarioSpec, engine_version: str) -> dict:
    return {
        "package_count": spec.package_count,
        "line_interval_ticks": spec.line_interval_ticks,
        "line_operators": spec.line_operators,  # PD-1
        "correction_workers": spec.correction_workers,  # PD-1
        "shift_ticks": spec.shift_ticks,
        "slowdown_speed": [spec.slowdown_speed.numerator, spec.slowdown_speed.denominator],
        "engine_version": engine_version,
    }


def config_fingerprint(spec: ScenarioSpec, engine_version: str) -> str:
    text = _canonical(config_payload(spec, engine_version))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def new_id() -> str:
    """Time-sortable identifier (UUIDv7-style): 48-bit ms timestamp plus random."""
    millis = time.time_ns() // 1_000_000
    return f"{millis:012x}{secrets.token_hex(10)}"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# --------------------------------------------------------------------- service


class PlanService:
    def __init__(
        self,
        conn: sqlite3.Connection,
        provider: ForecastProvider | None = None,
        spec: ScenarioSpec = NORMAL_SCENARIO,
        engine_version: str = ENGINE_VERSION,
    ) -> None:
        if spec != NORMAL_SCENARIO:
            raise ValueError("only the normal scenario is supported")
        if provider is None:  # production default; tests may inject a stub
            from ghostshift.forecast.provider import RealForecastProvider

            provider = RealForecastProvider()
        self.conn = conn
        self.provider = provider
        self.spec = spec
        self.engine_version = engine_version
        self._config_fp = config_fingerprint(spec, engine_version)
        self._comparable_key = build_comparable_key(spec, engine_version)

    # -- public

    def create_plan(
        self,
        window_length: int,
        basis: str,
        entered_values: Mapping[str, float] | None = None,
        origin: str = "interactive",
    ) -> dict[str, str]:
        """T1. Returns ``{"plan_id", "run_id"}``.

        ``origin`` labels the Run ('interactive' or 'generated', Requirement 11.21).
        """
        if origin not in ("interactive", "generated"):
            raise PlanError("INVALID_ORIGIN", str(origin))
        return self._create(
            window_length, basis, entered_values, supersede_run_id=None, origin=origin
        )

    def stale(self, plan_id: str) -> bool:
        """True when the fingerprint recomputed from current inputs differs."""
        plan = PlanRepo(self.conn).get(plan_id)
        if plan is None:
            raise PlanError("PLAN_NOT_FOUND", plan_id)
        history = HistoryRepo(self.conn).comparable_history(
            self._comparable_key, plan["window_length"]
        )
        current = forecast_fingerprint(self._config_fp, plan["window_length"], history.run_ids)
        return current != plan["forecast_fingerprint"]

    def refresh(self, plan_id: str) -> dict[str, str]:
        """Create a new Plan and cancel the older planned Run in one transaction."""
        plans, runs = PlanRepo(self.conn), RunRepo(self.conn)
        old = plans.get(plan_id)
        if old is None:
            raise PlanError("PLAN_NOT_FOUND", plan_id)
        run = runs.get_by_plan(plan_id)
        if run is None or run["state"] != "planned":
            raise PlanError("NOT_PLANNED", "only a planned Run can be refreshed")
        entered = json.loads(old["target_values_json"]) if old["basis"] == "entered" else None
        return self._create(old["window_length"], old["basis"], entered, supersede_run_id=run["id"])

    def edit_targets(
        self,
        plan_id: str,
        basis: str | None = None,
        target_values: Mapping[str, float] | None = None,
    ) -> dict[str, Any]:
        """Edit the basis and/or target values of a Plan whose Run is ``planned``.

        Runs ``BEGIN IMMEDIATE``, reads the Run state, and raises ``PlanFrozen``
        without any write unless it is ``planned`` (DDR-14, Requirements 28.1-28.3).
        Otherwise it appends one ``plan_change`` row per changed field and updates
        the Plan in the same transaction. ``initial_*`` columns are never touched.
        Giving ``target_values`` without ``basis`` means basis ``entered``. A
        ``neural``/``baseline`` basis without values takes that forecast's targets.
        """
        if basis is None and target_values is None:
            raise PlanError("INVALID_TARGET", "nothing to change")
        if basis is not None and basis not in BASES:
            raise PlanError("INVALID_BASIS", str(basis))
        new_basis = basis if basis is not None else "entered"
        if target_values is not None:
            if new_basis != "entered":
                raise PlanError("INVALID_TARGET", "target values need basis 'entered'")
            if set(target_values) != set(OUTCOMES):
                raise PlanError("INVALID_TARGET", f"entered values need keys {list(OUTCOMES)}")
        elif new_basis == "entered":
            raise PlanError("INVALID_TARGET", "basis 'entered' needs target values")

        try:
            with unit_of_work(self.conn, write=True):
                plans, runs = PlanRepo(self.conn), RunRepo(self.conn)
                plan = plans.get(plan_id)
                if plan is None:
                    raise PlanError("PLAN_NOT_FOUND", plan_id)
                run = runs.get_by_plan(plan_id)
                if run is None or run["state"] != "planned" or plan["frozen_seq"] is not None:
                    raise PlanFrozen(plan_id)

                if target_values is not None:
                    target = {k: target_values[k] for k in OUTCOMES}
                else:
                    target = self._forecast_targets(plan_id, new_basis)
                target_json = _canonical(target)

                now = _now()
                changes = []
                if new_basis != plan["basis"]:
                    changes.append(("basis", plan["basis"], new_basis))
                if target_json != plan["target_values_json"]:
                    changes.append(("target_values", plan["target_values_json"], target_json))
                for field, old, new in changes:
                    plans.insert_change({
                        "id": new_id(),
                        "plan_id": plan_id,
                        "change_seq": next_seq(self.conn),
                        "changed_at": now,
                        "field": field,
                        "old_value": old,
                        "new_value": new,
                    })
                if changes:
                    plans.update_target(plan_id, new_basis, target_json)
        except sqlite3.IntegrityError as exc:
            if "PLAN_FROZEN" in str(exc):  # defense in depth: the trigger fired
                raise PlanFrozen(plan_id) from exc
            raise
        return {"plan_id": plan_id, "basis": new_basis, "target_values": target,
                "changes": [c[0] for c in changes]}

    def _forecast_targets(self, plan_id: str, method: str) -> dict[str, float]:
        forecasts = self.conn.execute(
            "SELECT id, status, unavailable_reason FROM forecast WHERE plan_id = ? AND method = ?",
            (plan_id, method),
        ).fetchone()
        if forecasts is None or forecasts["status"] != "available":
            reason = forecasts["unavailable_reason"] if forecasts is not None else None
            raise PlanError("BASIS_UNAVAILABLE", reason or method)
        rows = self.conn.execute(
            "SELECT outcome, adjusted_value FROM forecast_value WHERE forecast_id = ?",
            (forecasts["id"],),
        ).fetchall()
        return {r["outcome"]: r["adjusted_value"] for r in rows}

    # -- internals

    def _create(
        self,
        window_length: int,
        basis: str,
        entered_values: Mapping[str, float] | None,
        supersede_run_id: str | None,
        origin: str = "interactive",
    ) -> dict[str, str]:
        if isinstance(window_length, bool) or not isinstance(window_length, int) or not (
            MIN_WINDOW <= window_length <= MAX_WINDOW
        ):
            raise PlanError("INVALID_WINDOW", f"window_length must be {MIN_WINDOW}..{MAX_WINDOW}")
        if basis not in BASES:
            raise PlanError("INVALID_BASIS", str(basis))
        if basis == "entered":
            if entered_values is None or set(entered_values) != set(OUTCOMES):
                raise PlanError("INVALID_TARGET", f"entered values need keys {list(OUTCOMES)}")

        # 1. consistent history snapshot (read transaction)
        with unit_of_work(self.conn, write=False):
            history = HistoryRepo(self.conn).comparable_history(
                self._comparable_key, window_length
            )

        # 2. forecasts from the provider, outside any write transaction
        pair = self.provider.forecast(history.runs, window_length, self.spec)

        if basis == "entered":
            target = {k: entered_values[k] for k in OUTCOMES}  # type: ignore[index]
        else:
            chosen = pair.neural if basis == "neural" else pair.baseline
            if chosen.status != "available":
                raise PlanError("BASIS_UNAVAILABLE", chosen.unavailable_reason or basis)
            target = chosen.target_values()
        target_json = _canonical(target)

        fingerprint = forecast_fingerprint(self._config_fp, window_length, history.run_ids)
        plan_id, run_id = new_id(), new_id()
        now = _now()

        # 3. one BEGIN IMMEDIATE transaction
        with unit_of_work(self.conn, write=True):
            configs, plans = ConfigRepo(self.conn), PlanRepo(self.conn)
            if supersede_run_id is not None:
                old = RunRepo(self.conn).get(supersede_run_id)
                if old is None or old["state"] != "planned":
                    raise PlanError("NOT_PLANNED", "the older Run is no longer planned")
                RunRepo(self.conn).set_state(supersede_run_id, "cancelled", ended_at=now)

            cfg = configs.get_by_fingerprint(self._config_fp)
            if cfg is None:
                config_id = new_id()
                configs.insert({
                    "id": config_id,
                    "schema_version": ROW_SCHEMA_VERSION,
                    "config_fingerprint": self._config_fp,
                    "comparable_key": self._comparable_key,
                    "config_json": _canonical(config_payload(self.spec, self.engine_version)),
                    "engine_version": self.engine_version,
                    "created_at": now,
                })
            else:
                config_id = cfg["id"]

            plans.insert({
                "id": plan_id,
                "schema_version": ROW_SCHEMA_VERSION,
                "config_id": config_id,
                "window_length": window_length,
                "eligible_count": history.used_count,
                "history_run_ids_json": _canonical(list(history.run_ids)),
                "forecast_fingerprint": fingerprint,
                "basis": basis,
                "target_values_json": target_json,
                "initial_basis": basis,
                "initial_target_values_json": target_json,
                "frozen_seq": None,
                "commit_seq": next_seq(self.conn),
                "created_at": now,
            })
            for record in (pair.neural, pair.baseline):
                self._insert_forecast(plan_id, record, now)
            RunRepo(self.conn).insert_planned({
                "id": run_id,
                "schema_version": ROW_SCHEMA_VERSION,
                "plan_id": plan_id,
                "config_id": config_id,
                "origin": origin,
                "engine_version": self.engine_version,
                "created_at": now,
            })
        return {"plan_id": plan_id, "run_id": run_id}

    def _insert_forecast(self, plan_id: str, record: ForecastRecord, now: str) -> None:
        forecasts = ForecastRepo(self.conn)
        forecast_id = new_id()

        def opt(obj: Any) -> str | None:
            return None if obj is None else _canonical(obj)

        forecasts.insert({
            "id": forecast_id,
            "schema_version": ROW_SCHEMA_VERSION,
            "plan_id": plan_id,
            "method": record.method,
            "status": record.status,
            "unavailable_reason": record.unavailable_reason,
            "fallback_identity": record.fallback_identity,
            "warnings_json": _canonical(list(record.warnings)),
            "model_params_json": opt(record.model_params),
            "scaling_json": opt(record.scaling),
            "training_run_ids_json": _canonical(list(record.training_run_ids)),
            "library_versions_json": opt(record.library_versions),
            "training_example_count": record.training_example_count,
            "commit_seq": next_seq(self.conn),
            "created_at": now,
        })
        if record.status != "available":
            return
        forecasts.insert_values([
            {
                "forecast_id": forecast_id,
                "outcome": v.outcome,
                "raw_value": v.raw_value,
                "adjusted_value": v.adjusted_value,
                "unit": v.unit,
                "adjustments_json": _canonical(list(v.adjustments)),
            }
            for v in record.values
        ])
        if record.categories:
            forecasts.insert_categories([
                {
                    "forecast_id": forecast_id,
                    "category": c.category,
                    "share": c.share,
                    "expected_count": c.expected_count,
                }
                for c in record.categories
            ])
