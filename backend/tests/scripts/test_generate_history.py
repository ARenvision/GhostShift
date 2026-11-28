"""Generated production history script (task 19.1).

Requirements 11.21, 12.11, 22.7, 10.4, 10.7.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

from ghostshift.persistence.db import connect
from ghostshift.services.plans import PlanService
from ghostshift.services.runs import RunService

ROOT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location(
    "generate_production_history", ROOT / "scripts" / "generate_production_history.py"
)
gen = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gen)


def test_generates_completed_runs_with_forecast_before_start(tmp_path, capsys):
    db = tmp_path / "gen.sqlite3"
    code = gen.main(["--db", str(db), "--count", "3", "--seed-base", "7"], venv_check=False)
    assert code == 0
    out = capsys.readouterr().out
    assert out.count("origin=generated") == 3
    assert "generated 3 simulation run(s)" in out

    conn = connect(db)
    try:
        runs = conn.execute("SELECT * FROM run ORDER BY created_at, id").fetchall()
        assert len(runs) == 3
        for run in runs:
            assert run["state"] == "completed"
            assert run["origin"] == "generated"
            forecasts = conn.execute(
                "SELECT commit_seq FROM forecast WHERE plan_id = ?", (run["plan_id"],)
            ).fetchall()
            assert len(forecasts) == 2  # neural and baseline records
            assert all(f["commit_seq"] < run["started_seq"] for f in forecasts)
    finally:
        conn.close()


def test_refuses_while_active_run_exists(tmp_path, capsys):
    db = tmp_path / "active.sqlite3"
    conn = connect(db)
    try:
        ids = PlanService(conn).create_plan(5, "entered", {
            "defect_count": 150.0, "correction_effort_min": 0.0, "full_stop_min": 0.0,
            "slowdown_loss_min": 0.0, "finish_min": 400.0,
        })
        RunService(conn).start(ids["run_id"])
    finally:
        conn.close()

    assert gen.main(["--db", str(db), "--count", "1"], venv_check=False) == gen.EXIT_ACTIVE_RUN
    assert "Active_Run" in capsys.readouterr().err

    conn = connect(db)
    try:
        rows = conn.execute("SELECT id, state FROM run").fetchall()
        assert [(r["id"], r["state"]) for r in rows] == [(ids["run_id"], "running")]
    finally:
        conn.close()


def test_wrong_interpreter_prints_command_and_fails(tmp_path, capsys):
    code = gen.main(["--db", str(tmp_path / "x.sqlite3")])
    if gen._same_interpreter(__import__("sys").executable, gen.VENV_PYTHON):
        return  # already the project interpreter; nothing to refuse
    assert code != 0
    assert ".venv" in capsys.readouterr().err
