"""Live evaluation tests (task 13.7; Requirements 15.3-15.7, 15.9, 15.11, 14.13).

Covers the F12 arithmetic, scoring rules of the v_forecast_error view, shared
Target_Run IDs, bounded vs raw bases, and a report that is valid whichever
method wins.
"""

from __future__ import annotations

import itertools
import math

import pytest

from ghostshift.forecast.evaluate import OUTCOMES, error_metrics, evaluate
from ghostshift.persistence.db import connect
from ghostshift.services.plans import (
    ForecastPair,
    ForecastRecord,
    ForecastValue,
    PlanService,
)
from ghostshift.services.plans import OUTCOMES as PLAN_OUTCOMES
from ghostshift.services.runs import RunService

_n = itertools.count(1)

# Summary used by the helpers: minutes = ticks / 600.
DEFAULT_SUMMARY = dict(defect=7, correction=6000, full_stop=600, slowdown=1200, finish=240000)
ACTUALS = {  # for DEFAULT_SUMMARY
    "defect_count": 7.0,
    "correction_effort_min": 10.0,
    "full_stop_min": 1.0,
    "slowdown_loss_min": 2.0,
    "finish_min": 400.0,
}


@pytest.fixture()
def conn(tmp_path):
    c = connect(tmp_path / "eval.sqlite3")
    yield c
    c.close()


def _seq(conn) -> int:
    return conn.execute("INSERT INTO ledger DEFAULT VALUES").lastrowid


def _unit(outcome: str) -> str:
    return "count" if outcome == "defect_count" else "minutes"


def _insert_forecast(conn, plan_id, method, status, raw, adj) -> None:
    fid = f"f{next(_n)}"
    conn.execute(
        "INSERT INTO forecast (id, schema_version, plan_id, method, status, commit_seq, created_at)"
        " VALUES (?,1,?,?,?,?,'t')",
        (fid, plan_id, method, status, _seq(conn)),
    )
    if status == "available":
        for o in OUTCOMES:
            conn.execute(
                "INSERT INTO forecast_value VALUES (?,?,?,?,?,'[]')",
                (fid, o, raw, adj, _unit(o)),
            )


def _config(conn) -> str:
    conn.execute(
        "INSERT OR IGNORE INTO config_snapshot VALUES ('cfg',1,'cfp','ck','{}','1.0.0','t')"
    )
    return "cfg"


def make_run(
    conn,
    neural=("available", 4.0, 5.0),
    baseline=("available", 9.0, 8.0),
    late=(),
    summary=None,
    complete=True,
) -> str:
    """Insert a plan, forecasts and a (completed) run directly in SQL."""
    k = next(_n)
    pid, rid = f"p{k}", f"r{k}"
    conn.execute(
        "INSERT INTO plan VALUES (?,1,?,5,0,'[]','ffp','baseline','{}','baseline','{}',?,?,'t')",
        (pid, _config(conn), _seq(conn), _seq(conn)),
    )
    conn.execute(
        "INSERT INTO run (id, schema_version, plan_id, config_id, origin, state, "
        "engine_version, created_at) VALUES (?,1,?,?,'interactive','planned','1.0.0','t')",
        (rid, pid, "cfg"),
    )
    specs = {"neural": neural, "baseline": baseline}
    for m, spec in specs.items():
        if m not in late:
            _insert_forecast(conn, pid, m, *spec)
    conn.execute("UPDATE run SET state='running', started_seq=? WHERE id=?", (_seq(conn), rid))
    for m in late:  # saved after execution started
        _insert_forecast(conn, pid, m, *specs[m])
    if complete:
        s = {**DEFAULT_SUMMARY, **(summary or {})}
        conn.execute(
            "INSERT INTO run_summary VALUES (?,1,100,?,?,?,'{}',?,?,2,3,4000,0,'{}','t')",
            (rid, s["finish"], s["correction"], s["defect"], s["full_stop"], s["slowdown"]),
        )
        conn.execute("UPDATE run SET state='completed', completion_seq=? WHERE id=?", (_seq(conn), rid))
    return rid


# ------------------------------------------------------------------- F12

def test_f12_error_metrics_arithmetic():
    mae, rmse, n = error_metrics([2.0, -3.0])
    assert n == 2
    assert mae == pytest.approx(2.5)
    assert rmse == pytest.approx(2.5495, abs=5e-5)
    assert rmse == pytest.approx(math.sqrt(6.5))


def test_error_metrics_empty():
    assert error_metrics([]) == (None, None, 0)


# ------------------------------------------------------------ integration

class StubProvider:
    """Both forecasts available; bounded differs from raw."""

    def forecast(self, history, window_length, spec):
        def vals(raw, adj):
            return tuple(ForecastValue(o, raw, adj, _unit(o)) for o in PLAN_OUTCOMES)

        return ForecastPair(
            neural=ForecastRecord("neural", "available", values=vals(4.0, 5.0)),
            baseline=ForecastRecord("baseline", "available", values=vals(9.0, 8.0)),
        )


def _run_through_services(conn, defect: int) -> str:
    ids = PlanService(conn, StubProvider()).create_plan(5, "baseline")
    RunService(conn, seed_source=lambda: 12345).start(ids["run_id"])
    conn.execute(
        "INSERT INTO run_summary VALUES (?,1,100,240000,6000,?,'{}',600,1200,2,3,4000,0,'{}','t')",
        (ids["run_id"], defect),
    )
    conn.execute(
        "UPDATE run SET state='completed', completion_seq=? WHERE id=?",
        (_seq(conn), ids["run_id"]),
    )
    return ids["run_id"]


def test_integration_plan_start_complete_scores_both_methods(conn):
    r1 = _run_through_services(conn, 7)
    r2 = _run_through_services(conn, 9)
    rep = evaluate(conn)
    assert rep["basis"] == "bounded" and rep["primary"] is True
    assert rep["target_run_ids"] == sorted([r1, r2])
    assert rep["n_scored"] == 2
    d = rep["outcomes"]["defect_count"]
    n, b = d["methods"]["neural"], d["methods"]["baseline"]
    assert n["n_scored"] == b["n_scored"] == 2
    assert n["unit"] == "count"
    # neural adjusted 5: errors 2 and 4. baseline adjusted 8: errors -1 and 1.
    assert n["mae"] == pytest.approx(3.0)
    assert n["rmse"] == pytest.approx(math.sqrt(10.0))
    assert b["mae"] == pytest.approx(1.0) and b["rmse"] == pytest.approx(1.0)
    assert d["better_method"] == "baseline"
    run_id, predicted, actual, signed, abs_e = n["errors"][0]
    assert predicted == 5.0 and signed == pytest.approx(actual - 5.0) and abs_e == abs(signed)
    # minutes are converted from ticks: 6000 ticks = 10 min, 240000 ticks = 400 min.
    fin = rep["outcomes"]["finish_min"]["methods"]["neural"]
    assert fin["unit"] == "minutes"
    assert fin["errors"][0][2] == pytest.approx(400.0)
    assert rep["outcomes"]["correction_effort_min"]["methods"]["baseline"]["errors"][0][2] == pytest.approx(10.0)


# ------------------------------------------------------------- scoring rules

def test_run_with_one_method_available_is_excluded_for_both(conn):
    ok = make_run(conn)
    one = make_run(conn, neural=("unavailable", 0.0, 0.0))
    rep = evaluate(conn)
    assert rep["target_run_ids"] == [ok]
    for o in OUTCOMES:
        for m in ("neural", "baseline"):
            ids = {e[0] for e in rep["outcomes"][o]["methods"][m]["errors"]}
            assert ids == {ok} and one not in ids


def test_forecast_committed_after_start_is_excluded(conn):
    ok = make_run(conn)
    late = make_run(conn, late=("neural",))
    rep = evaluate(conn)
    assert rep["target_run_ids"] == [ok]
    assert late not in {e[0] for e in rep["outcomes"]["finish_min"]["methods"]["baseline"]["errors"]}


def test_only_completed_runs_are_scored(conn):
    ok = make_run(conn)
    make_run(conn, complete=False)  # still running, no summary
    assert evaluate(conn)["target_run_ids"] == [ok]


def test_bounded_and_raw_bases_differ(conn):
    rid = make_run(conn)
    bounded, raw = evaluate(conn, "bounded"), evaluate(conn, "raw")
    assert bounded["target_run_ids"] == raw["target_run_ids"] == [rid]
    assert raw["primary"] is False and "not the primary" in raw["label"]
    b = bounded["outcomes"]["defect_count"]["methods"]["neural"]
    r = raw["outcomes"]["defect_count"]["methods"]["neural"]
    assert b["errors"][0][1] == 5.0 and r["errors"][0][1] == 4.0
    assert b["mae"] == pytest.approx(2.0) and r["mae"] == pytest.approx(3.0)
    # raw baseline 9 -> error -2; bounded baseline 8 -> error -1
    assert raw["outcomes"]["defect_count"]["methods"]["baseline"]["mae"] == pytest.approx(2.0)
    assert bounded["outcomes"]["defect_count"]["methods"]["baseline"]["mae"] == pytest.approx(1.0)


def test_invalid_basis_rejected(conn):
    with pytest.raises(ValueError):
        evaluate(conn, "other")


# ----------------------------------------------------------- winner reporting

def _assert_well_formed(rep):
    assert set(rep["outcomes"]) == set(OUTCOMES)
    for o in OUTCOMES:
        entry = rep["outcomes"][o]
        assert entry["better_method"] in ("neural", "baseline", "tie", None)
        for m in ("neural", "baseline"):
            assert entry["methods"][m]["n_scored"] == rep["n_scored"]
    assert rep["experimental"] is True and rep["small_sample"] is True


def test_report_valid_when_baseline_wins(conn):
    make_run(conn, neural=("available", 0.0, 0.0), baseline=("available", 7.0, 7.0))
    rep = evaluate(conn)
    _assert_well_formed(rep)
    assert rep["outcomes"]["defect_count"]["better_method"] == "baseline"


def test_report_valid_when_neural_wins(conn):
    make_run(conn, neural=("available", 7.0, 7.0), baseline=("available", 0.0, 0.0))
    rep = evaluate(conn)
    _assert_well_formed(rep)
    assert rep["outcomes"]["defect_count"]["better_method"] == "neural"


def test_report_allows_ties(conn):
    make_run(conn, neural=("available", 5.0, 5.0), baseline=("available", 9.0, 9.0),
             summary={"defect": 7})  # errors +2 and -2
    rep = evaluate(conn)
    _assert_well_formed(rep)
    assert rep["outcomes"]["defect_count"]["better_method"] == "tie"


def test_empty_report_has_no_exception(conn):
    rep = evaluate(conn)
    assert rep["target_run_ids"] == [] and rep["n_scored"] == 0
    assert rep["small_sample"] is True
    for o in OUTCOMES:
        assert rep["outcomes"][o]["better_method"] is None
        for m in ("neural", "baseline"):
            e = rep["outcomes"][o]["methods"][m]
            assert e["n_scored"] == 0 and e["mae"] is None and e["rmse"] is None and e["errors"] == []
    assert evaluate(conn, "raw")["n_scored"] == 0
