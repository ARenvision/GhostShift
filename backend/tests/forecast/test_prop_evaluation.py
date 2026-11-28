"""Property test for live evaluation arithmetic and shared targets.

Feature: ghostshift-production-intelligence, Property 23: Evaluation arithmetic and shared targets

Validates: Requirements 15.3, 15.4, 15.5, 15.6, 15.7, 15.8, 15.9, 15.11, 20.27
No assertion requires the neural model to win.
"""

from __future__ import annotations

import itertools
import math
import tempfile
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from ghostshift.forecast.evaluate import METHODS, OUTCOMES, evaluate
from ghostshift.forecast.walkforward import WALK_FORWARD_LABEL
from ghostshift.persistence.db import connect

_UNIT = {o: ("count" if o == "defect_count" else "minutes") for o in OUTCOMES}

# Predictions are multiples of 0.25 so they are exact in floating point.
_pred = st.integers(0, 4000).map(lambda i: i / 4.0)
_pred_pair = st.tuples(_pred, _pred)  # (raw, adjusted)
_method = st.fixed_dictionaries(
    {
        "available": st.booleans(),
        "late": st.booleans(),
        "values": st.fixed_dictionaries({o: _pred_pair for o in OUTCOMES}),
    }
)
_actual = st.fixed_dictionaries(
    {
        "defect": st.integers(0, 500),
        "correction": st.integers(0, 288000),
        "full_stop": st.integers(0, 288000),
        "slowdown": st.integers(0, 288000),
        "finish": st.integers(0, 300000),
    }
)
_run = st.fixed_dictionaries(
    {
        "neural": _method,
        "baseline": _method,
        "completed": st.booleans(),
        "actual": _actual,
    }
)


def _seq(conn) -> int:
    return conn.execute("INSERT INTO ledger DEFAULT VALUES").lastrowid


def _insert_forecast(conn, counter, plan_id, method, spec) -> None:
    fid = f"f{next(counter)}"
    status = "available" if spec["available"] else "unavailable"
    conn.execute(
        "INSERT INTO forecast (id, schema_version, plan_id, method, status, commit_seq, created_at)"
        " VALUES (?,1,?,?,?,?,'t')",
        (fid, plan_id, method, status, _seq(conn)),
    )
    if spec["available"]:
        for o in OUTCOMES:
            raw, adj = spec["values"][o]
            conn.execute(
                "INSERT INTO forecast_value VALUES (?,?,?,?,?,'[]')",
                (fid, o, raw, adj, _UNIT[o]),
            )


def _insert_run(conn, counter, spec) -> str:
    k = next(counter)
    pid, rid = f"p{k}", f"r{k}"
    conn.execute(
        "INSERT OR IGNORE INTO config_snapshot VALUES ('cfg',1,'cfp','ck','{}','1.0.0','t')"
    )
    conn.execute(
        "INSERT INTO plan VALUES (?,1,?,5,0,'[]','ffp','baseline','{}','baseline','{}',?,?,'t')",
        (pid, "cfg", _seq(conn), _seq(conn)),
    )
    conn.execute(
        "INSERT INTO run (id, schema_version, plan_id, config_id, origin, state, "
        "engine_version, created_at) VALUES (?,1,?,?,'interactive','planned','1.0.0','t')",
        (rid, pid, "cfg"),
    )
    for m in METHODS:
        if not spec[m]["late"]:
            _insert_forecast(conn, counter, pid, m, spec[m])
    conn.execute("UPDATE run SET state='running', started_seq=? WHERE id=?", (_seq(conn), rid))
    for m in METHODS:
        if spec[m]["late"]:
            _insert_forecast(conn, counter, pid, m, spec[m])
    if spec["completed"]:
        a = spec["actual"]
        conn.execute(
            "INSERT INTO run_summary VALUES (?,1,100,?,?,?,'{}',?,?,2,3,4000,0,'{}','t')",
            (rid, a["finish"], a["correction"], a["defect"], a["full_stop"], a["slowdown"]),
        )
        conn.execute(
            "UPDATE run SET state='completed', completion_seq=? WHERE id=?", (_seq(conn), rid)
        )
    else:  # only one run may be active at a time; a non-completed run is cancelled
        conn.execute("UPDATE run SET state='cancelled' WHERE id=?", (rid,))
    return rid


def _actual_value(outcome: str, a: dict) -> float:
    if outcome == "defect_count":
        return float(a["defect"])
    key = {
        "correction_effort_min": "correction",
        "full_stop_min": "full_stop",
        "slowdown_loss_min": "slowdown",
        "finish_min": "finish",
    }[outcome]
    return a[key] / 600.0  # ticks / 600 = minutes


def _scored(spec) -> bool:
    return (
        spec["completed"]
        and all(spec[m]["available"] and not spec[m]["late"] for m in METHODS)
    )


# Feature: ghostshift-production-intelligence, Property 23: Evaluation arithmetic and shared targets
@settings(max_examples=50, deadline=None, database=None)
@given(runs=st.lists(_run, min_size=0, max_size=6))
def test_property_23_evaluation_arithmetic_and_shared_targets(runs):
    with tempfile.TemporaryDirectory() as tmp:
        conn = connect(Path(tmp) / "eval.sqlite3")
        try:
            counter = itertools.count(1)
            ids = [_insert_run(conn, counter, spec) for spec in runs]
            reports = {b: evaluate(conn, b) for b in ("bounded", "raw")}
        finally:
            conn.close()

    expected_ids = sorted(rid for rid, spec in zip(ids, runs) if _scored(spec))
    by_id = dict(zip(ids, runs))

    for basis, rep in reports.items():
        idx = 1 if basis == "bounded" else 0  # adjusted vs raw
        # Scored runs are exactly the completed, both-available, both-committed runs.
        assert rep["target_run_ids"] == expected_ids
        assert rep["n_scored"] == len(expected_ids)
        assert rep["primary"] is (basis == "bounded")
        assert set(rep["outcomes"]) == set(OUTCOMES)

        # The walk-forward label differs from the live label.
        assert WALK_FORWARD_LABEL != rep["label"]

        for o in OUTCOMES:
            entry = rep["outcomes"][o]
            maes = {}
            run_sets = {}
            for m in METHODS:
                me = entry["methods"][m]
                assert me["unit"] == _UNIT[o]
                assert me["n_scored"] == len(expected_ids)
                run_sets[m] = sorted(e[0] for e in me["errors"])

                errs = [
                    _actual_value(o, by_id[r]["actual"]) - by_id[r][m]["values"][o][idx]
                    for r in expected_ids
                ]
                if errs:
                    exp_mae = sum(abs(e) for e in errs) / len(errs)
                    exp_rmse = math.sqrt(sum(e * e for e in errs) / len(errs))
                    assert math.isclose(me["mae"], exp_mae, rel_tol=1e-9, abs_tol=1e-9)
                    assert math.isclose(me["rmse"], exp_rmse, rel_tol=1e-9, abs_tol=1e-9)
                    assert me["rmse"] >= me["mae"] - 1e-9
                else:
                    assert me["mae"] is None and me["rmse"] is None
                maes[m] = me["mae"]
            # Same run IDs for both methods.
            assert run_sets["neural"] == run_sets["baseline"] == expected_ids

            # better_method is consistent with the MAEs, ties included.
            better = entry["better_method"]
            assert better in ("neural", "baseline", "tie", None)
            if not expected_ids:
                assert better is None
            else:
                n_mae, b_mae = maes["neural"], maes["baseline"]
                if better == "tie":
                    assert math.isclose(n_mae, b_mae, rel_tol=1e-9, abs_tol=1e-9)
                elif better == "neural":
                    assert n_mae < b_mae
                else:
                    assert better == "baseline" and b_mae < n_mae
