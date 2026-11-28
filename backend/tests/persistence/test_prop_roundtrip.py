# Feature: ghostshift-production-intelligence, Property 24: Persistence and serialization round trip
# **Validates: Requirements 5.2, 7.8, 7.9, 15.1, 11.19**
"""Write a full 5,000-package Timeline through the repositories and read it back."""

import json
import tempfile
from pathlib import Path

from hypothesis import given, settings, strategies as st

from ghostshift.engine.config import DefectSpec, InterruptionSpec, Realization
from ghostshift.engine.config import NORMAL_SCENARIO
from ghostshift.engine.realization import (
    draw_realization, realization_hash, rng_details,
)
from ghostshift.engine.simulate import simulate
from ghostshift.persistence.db import connect, next_seq, unit_of_work
from ghostshift.persistence.repositories import (
    ConfigRepo, PlanRepo, RunRepo, TimelineRepo,
)

# Engine -> schema mapping (phases 1..4 are a..d; event type names differ).
PHASE_MAP = {1: "a", 2: "b", 3: "c", 4: "d"}
KIND_MAP = {
    "package_accepted": "release_inspect",
    "defect_detected": "defect_detected",
    "correction_start": "correction_start",
    "correction_complete": "correction_end",
    "interruption_begin": "interruption_start",
    "interruption_end": "interruption_end",
}

NOW = "2024-01-01T00:00:00Z"


def _scalar(conn, sql, *args):
    return conn.execute(sql, args).fetchone()[0]


@settings(max_examples=25, deadline=None, database=None)
@given(seed=st.integers(min_value=0, max_value=2**128 - 1))
def test_prop_persistence_round_trip(seed):
    real = draw_realization(seed)
    tl = simulate(NORMAL_SCENARIO, real)
    h = realization_hash(real)
    details = rng_details()

    with tempfile.TemporaryDirectory() as tmp:
        conn = connect(Path(tmp) / "rt.sqlite3")
        try:
            with unit_of_work(conn):
                ConfigRepo(conn).insert({
                    "id": "cfg", "schema_version": 1, "config_fingerprint": "fp",
                    "comparable_key": "ck", "config_json": "{}",
                    "engine_version": "1.0.0", "created_at": NOW,
                })
                PlanRepo(conn).insert({
                    "id": "plan", "schema_version": 1, "config_id": "cfg",
                    "window_length": 5, "eligible_count": 0,
                    "history_run_ids_json": "[]", "forecast_fingerprint": "ff",
                    "basis": "baseline", "target_values_json": "{}",
                    "initial_basis": "baseline", "initial_target_values_json": "{}",
                    "frozen_seq": None, "commit_seq": next_seq(conn), "created_at": NOW,
                })
                RunRepo(conn).insert_planned({
                    "id": "run", "schema_version": 1, "plan_id": "plan",
                    "config_id": "cfg", "engine_version": "1.0.0", "created_at": NOW,
                })
                t = TimelineRepo(conn)
                t.insert_packages([
                    {"run_id": "run", "package_id": p.package_id,
                     "release_ticks": p.release_tick, "category": p.category,
                     "duration_ticks": p.duration_ticks, "worker_id": p.worker,
                     "start_ticks": p.start, "finish_ticks": p.finish}
                    for p in tl.packages
                ])
                t.insert_interruptions([
                    {"run_id": "run", "event_id": i.event_id,
                     "checkpoint_package": i.checkpoint_package, "kind": i.kind,
                     "duration_ticks": i.elapsed_ticks, "start_ticks": i.start,
                     "end_ticks": i.end, "delay_ticks": i.delay_ticks}
                    for i in tl.interruptions
                ])
                t.insert_events([
                    {"run_id": "run", "seq": e.seq, "time_ticks": e.tick,
                     "phase": PHASE_MAP[e.phase], "kind": KIND_MAP[e.type],
                     "package_id": e.package_id, "worker_id": e.worker_id,
                     "interruption_event_id": e.interruption_id, "payload_json": None}
                    for e in tl.events
                ])
                PlanRepo(conn).set_frozen_seq("plan", next_seq(conn))
                RunRepo(conn).set_state(
                    "run", "running", root_seed=str(seed),
                    rng_details_json=json.dumps(details, sort_keys=True),
                    realization_hash=h, started_seq=next_seq(conn), started_at=NOW,
                )

            # Read back.
            run = RunRepo(conn).get("run")
            assert run["state"] == "running"
            assert isinstance(run["root_seed"], str)
            assert int(run["root_seed"]) == seed
            assert json.loads(run["rng_details_json"]) == details
            assert run["realization_hash"] == h

            pk = t.list_packages("run")
            assert len(pk) == len(tl.packages) == 5000
            for row, p in zip(pk, tl.packages):
                assert (
                    row["package_id"], row["release_ticks"], row["category"],
                    row["duration_ticks"], row["worker_id"], row["start_ticks"],
                    row["finish_ticks"],
                ) == (
                    p.package_id, p.release_tick, p.category, p.duration_ticks,
                    p.worker, p.start, p.finish,
                )

            it = t.list_interruptions("run")
            assert [
                (r["event_id"], r["checkpoint_package"], r["kind"], r["duration_ticks"],
                 r["start_ticks"], r["end_ticks"], r["delay_ticks"]) for r in it
            ] == [
                (i.event_id, i.checkpoint_package, i.kind, i.elapsed_ticks,
                 i.start, i.end, i.delay_ticks) for i in tl.interruptions
            ]

            ev = conn.execute(
                "SELECT * FROM run_event WHERE run_id = 'run' ORDER BY seq"
            ).fetchall()
            assert [
                (r["seq"], r["time_ticks"], r["phase"], r["kind"], r["package_id"],
                 r["worker_id"], r["interruption_event_id"]) for r in ev
            ] == [
                (e.seq, e.tick, PHASE_MAP[e.phase], KIND_MAP[e.type], e.package_id,
                 e.worker_id, e.interruption_id) for e in tl.events
            ]

            # Hash recomputed from stored rows equals the stored hash.
            rebuilt = Realization(
                defects=tuple(
                    DefectSpec(package_id=r["package_id"], category=r["category"],
                               duration_ticks=r["duration_ticks"])
                    for r in pk if r["category"] is not None
                ),
                interruptions=tuple(
                    InterruptionSpec(event_id=r["event_id"],
                                     checkpoint_package=r["checkpoint_package"],
                                     kind=r["kind"], duration_ticks=r["duration_ticks"])
                    for r in it
                ),
            )
            assert realization_hash(rebuilt) == run["realization_hash"]
            assert rebuilt == real

            # Stored integer columns are integers (SQLite storage class and Python type).
            for table, cols in (
                ("package", ("package_id", "release_ticks", "category", "duration_ticks",
                             "worker_id", "start_ticks", "finish_ticks")),
                ("interruption", ("event_id", "checkpoint_package", "duration_ticks",
                                  "start_ticks", "end_ticks", "delay_ticks")),
                ("run_event", ("seq", "time_ticks", "package_id", "worker_id",
                               "interruption_event_id")),
            ):
                for col in cols:
                    bad = _scalar(
                        conn,
                        f"SELECT COUNT(*) FROM {table} WHERE {col} IS NOT NULL "
                        f"AND typeof({col}) <> 'integer'",
                    )
                    assert bad == 0, f"{table}.{col} holds non-integer values"
            for row in pk:
                for col in ("release_ticks", "duration_ticks", "start_ticks", "finish_ticks"):
                    assert row[col] is None or type(row[col]) is int
        finally:
            conn.close()
