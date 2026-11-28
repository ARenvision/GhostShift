"""Walk-forward evaluation tests (task 13.8; Requirements 15.8, 13.3)."""

from __future__ import annotations

import itertools

import pytest

from ghostshift.forecast import walkforward
from ghostshift.forecast.evaluate import evaluate
from ghostshift.forecast.features import HistorySummary
from ghostshift.forecast.neural import neural_forecast as real_neural_forecast
from ghostshift.forecast.walkforward import WALK_FORWARD_LABEL, walk_forward, walk_forward_from_db
from ghostshift.persistence.db import connect

_n = itertools.count(1)


def _hist(count: int) -> list[HistorySummary]:
    """In-bounds runs: n 100.., E = 3n, F 10, S 5, C inside the bounds window."""
    return [
        HistorySummary(n=100 + 3 * i, E=3.0 * (100 + 3 * i), F=10.0, S=5.0, C=430.0 + i)
        for i in range(count)
    ]


def test_baseline_only_short_history_hand_example():
    runs = [
        HistorySummary(n=100, E=300.0, F=10.0, S=0.0, C=420.0),
        HistorySummary(n=120, E=360.0, F=10.0, S=0.0, C=430.0),
        HistorySummary(n=140, E=420.0, F=10.0, S=0.0, C=440.0),
    ]
    report = walk_forward(runs, correction_workers=1)
    # step 1 predicts n=100 (actual 120, error 20); step 2 predicts mean 110 (actual 140, error 30)
    base = report["outcomes"]["defect_count"]["baseline_all_available_steps"]
    assert base["n"] == 2
    assert base["mae"] == pytest.approx(25.0)
    assert base["rmse"] == pytest.approx(((400 + 900) / 2) ** 0.5)
    assert report["baseline_indices"] == [1, 2]
    assert report["target_indices"] == []  # neural unavailable below 5 runs
    assert report["outcomes"]["defect_count"]["better_method"] is None


def test_training_excludes_target_and_later_runs(monkeypatch):
    seen: list[int] = []

    def spy(history):
        seen.append(len(history))
        return real_neural_forecast(history)

    monkeypatch.setattr(walkforward, "neural_forecast", spy)
    walk_forward(_hist(7), correction_workers=1)
    assert seen == [1, 2, 3, 4, 5, 6]  # step t sees exactly history[:t]


def test_shared_step_indices_for_both_methods():
    report = walk_forward(_hist(7), correction_workers=1)
    assert report["baseline_indices"] == [1, 2, 3, 4, 5, 6]
    assert report["target_indices"] == [5, 6]
    for outcome in report["outcomes"].values():
        assert outcome["methods"]["neural"]["n"] == 2
        assert outcome["methods"]["baseline"]["n"] == 2
        assert outcome["better_method"] in ("neural", "baseline", "tie")


def _insert_run(conn, defect: int, with_forecast: bool) -> None:
    k = next(_n)
    pid, rid = f"p{k}", f"r{k}"
    seq = lambda: conn.execute("INSERT INTO ledger DEFAULT VALUES").lastrowid  # noqa: E731
    conn.execute(
        "INSERT OR IGNORE INTO config_snapshot VALUES ('cfg',1,'cfp','ck','{}','1.0.0','t')"
    )
    conn.execute(
        "INSERT INTO plan VALUES (?,1,'cfg',5,0,'[]','ffp','baseline','{}','baseline','{}',?,?,'t')",
        (pid, seq(), seq()),
    )
    conn.execute(
        "INSERT INTO run (id, schema_version, plan_id, config_id, origin, state, "
        "engine_version, created_at) VALUES (?,1,?,'cfg','interactive','planned','1.0.0','t')",
        (rid, pid),
    )
    if with_forecast:
        fid = f"f{k}"
        conn.execute(
            "INSERT INTO forecast (id, schema_version, plan_id, method, status, commit_seq, "
            "created_at) VALUES (?,1,?,'baseline','available',?,'t')",
            (fid, pid, seq()),
        )
        conn.execute(
            "INSERT INTO forecast_value VALUES (?,'defect_count',5.0,5.0,'count','[]')", (fid,)
        )
    conn.execute("UPDATE run SET state='running', started_seq=? WHERE id=?", (seq(), rid))
    conn.execute(
        "INSERT INTO run_summary VALUES (?,1,100,240000,6000,?,'{}',600,1200,2,3,4000,0,'{}','t')",
        (rid, defect),
    )
    conn.execute("UPDATE run SET state='completed', completion_seq=? WHERE id=?", (seq(), rid))


def _counts(conn) -> tuple[int, int, int]:
    return tuple(  # type: ignore[return-value]
        conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        for t in ("forecast", "forecast_value", "forecast_category")
    )


@pytest.fixture()
def conn(tmp_path):
    c = connect(tmp_path / "wf.sqlite3")
    yield c
    c.close()


def test_from_db_writes_no_forecast_rows(conn):
    for i in range(6):
        _insert_run(conn, 100 + i, with_forecast=(i == 0))
    conn.commit()
    before = _counts(conn)
    assert before[0] == 1
    report = walk_forward_from_db(conn, "ck", 10)
    assert report["n_runs"] == 6
    assert report["baseline_indices"] == [1, 2, 3, 4, 5]
    assert _counts(conn) == before


def test_label_differs_from_live_evaluate(conn):
    report = walk_forward(_hist(2), correction_workers=1)
    assert report["label"] == WALK_FORWARD_LABEL
    assert report["label"] != evaluate(conn)["label"]
