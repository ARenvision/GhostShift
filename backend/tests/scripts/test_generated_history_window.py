"""Generated runs in the History_Window and the evaluation (task 19.2).

Requirements 20.33, 11.21, 12.5, 12.11.

Eight generated runs are produced once (3, then 5 more) into a tmp DB and read
back through the API. Neural needs 5 comparable runs (MIN_COMPARABLE_RUNS), so
runs with index 0-4 have an unavailable neural forecast and are not scored
(v_forecast_error needs BOTH methods available); runs 5-7 are scored.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ghostshift.api.main import create_app
from ghostshift.persistence.db import connect

ROOT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location(
    "generate_production_history", ROOT / "scripts" / "generate_production_history.py"
)
gen = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gen)

WINDOW = 5
SEED_BASE = 11


def _run_ids_in_completion_order(db) -> list[str]:
    conn = connect(db)
    try:
        return [
            r["id"]
            for r in conn.execute(
                "SELECT id FROM run WHERE state = 'completed' ORDER BY completion_seq"
            )
        ]
    finally:
        conn.close()


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    db = tmp_path_factory.mktemp("genwin") / "gen.sqlite3"
    assert gen.main(["--db", str(db), "--count", "3", "--seed-base", str(SEED_BASE)],
                    venv_check=False) == 0
    first_ids = _run_ids_in_completion_order(db)
    with TestClient(create_app(db)) as client:
        early = client.get(f"/api/history?window={WINDOW}").json()

    # Continue with different seeds; the script reads the 3 existing runs as history.
    assert gen.main(["--db", str(db), "--count", "5", "--seed-base", str(SEED_BASE + 100)],
                    venv_check=False) == 0
    all_ids = _run_ids_in_completion_order(db)
    with TestClient(create_app(db)) as client:
        late = client.get(f"/api/history?window={WINDOW}").json()
        evaluation = client.get("/api/evaluation").json()
        plans = {}
        conn = connect(db)
        try:
            rows = conn.execute("SELECT id, plan_id FROM run").fetchall()
        finally:
            conn.close()
        for r in rows:
            plans[r["id"]] = client.get(f"/api/plans/{r['plan_id']}").json()
    return {
        "db": db, "first_ids": first_ids, "all_ids": all_ids, "early": early,
        "late": late, "evaluation": evaluation, "plans": plans,
    }


def test_history_window_uses_fewer_than_n_then_most_recent_n(world):
    early, late = world["early"], world["late"]
    assert len(world["first_ids"]) == 3
    # Fewer runs than the selected N=5: the count shown is the count used.
    assert early["window_length"] == WINDOW
    assert early["used_count"] == 3 < WINDOW
    assert early["run_ids"] == world["first_ids"]  # completion order, oldest first
    assert [r["origin"] for r in early["runs"]] == ["generated"] * 3

    assert len(world["all_ids"]) == 8
    assert world["all_ids"][:3] == world["first_ids"]
    assert late["used_count"] == WINDOW
    assert late["run_ids"] == world["all_ids"][-WINDOW:]  # the 5 most recent
    assert all(r["origin"] == "generated" for r in late["runs"])


def test_displayed_count_is_count_used_and_plan_stores_it(world):
    for body in (world["early"], world["late"]):
        assert body["used_count"] == len(body["run_ids"]) == len(body["runs"])
        assert [r["run_id"] for r in body["runs"]] == body["run_ids"]

    # Plan i was created after i completed runs: eligible_count == used_count then.
    for i, run_id in enumerate(world["all_ids"]):
        plan = world["plans"][run_id]
        expected = min(i, WINDOW)
        assert plan["eligible_count"] == expected
        assert len(plan["history_run_ids"]) == plan["eligible_count"]
        assert plan["history_run_ids"] == world["all_ids"][max(0, i - WINDOW):i]


def test_forecast_before_execution_and_generated_runs_are_scored(world):
    conn = connect(world["db"])
    try:
        for i in (2, 5, 7):
            run = conn.execute(
                "SELECT plan_id, started_seq FROM run WHERE id = ?", (world["all_ids"][i],)
            ).fetchone()
            seqs = [
                r["commit_seq"]
                for r in conn.execute(
                    "SELECT commit_seq FROM forecast WHERE plan_id = ?", (run["plan_id"],)
                )
            ]
            assert len(seqs) == 2 and all(s < run["started_seq"] for s in seqs)
    finally:
        conn.close()

    ev = world["evaluation"]
    targets = ev["target_run_ids"]
    ids = world["all_ids"]
    # Baseline is available from index 1 but neural only from index 5 (needs 5 runs),
    # and a target needs both methods, so runs 0-4 are not scored.
    assert targets == sorted(ids[5:])
    assert ev["n_scored"] == 3
    for outcome in ev["outcomes"].values():
        for method in ("neural", "baseline"):
            scored = {row[0] for row in outcome["methods"][method]["errors"]}
            assert ids[7] in scored
            assert outcome["methods"][method]["n_scored"] == 3
    # Earlier runs, whose neural forecast was unavailable, are not scored.
    assert ids[2] not in targets
