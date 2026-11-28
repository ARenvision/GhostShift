"""Property 17: Comparable history selection (task 12.16).

Validates: Requirements 12.3, 12.4, 12.5, 12.6, 12.7, 12.8, 12.9, 11.15, 15.12.
"""

# Feature: ghostshift-production-intelligence, Property 17: Comparable history selection

from __future__ import annotations

import itertools
import sqlite3
import tempfile
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from ghostshift.persistence.migrate import migrate
from ghostshift.persistence.repositories import HistoryRepo

_n = itertools.count(1)
KEYS = ["key-a", "key-b", "key-c"]
STATES = ["planned", "running", "paused", "completed", "cancelled", "failed"]


def add_config(c, key) -> str:
    cid = f"cfg{next(_n)}"
    c.execute(
        "INSERT INTO config_snapshot VALUES (?,1,?,?,'{}','1.0','t')", (cid, f"fp-{cid}", key)
    )
    return cid


def add_run(c, config_id, final_state="completed", seq=None, origin="interactive") -> str:
    """Insert a running Run with a summary, then move it to ``final_state``."""
    k = next(_n)
    pid, rid = f"plan{k}", f"run{k}"
    c.execute(
        "INSERT INTO plan VALUES (?,1,?,5,0,'[]','ffp','baseline','{}','baseline','{}',1,1,'t')",
        (pid, config_id),
    )
    c.execute(
        "INSERT INTO run (id, schema_version, plan_id, config_id, origin, state, "
        "engine_version, created_at) VALUES (?,1,?,?,?,'planned','1.0','t')",
        (rid, pid, config_id, origin),
    )
    if final_state == "planned":
        return rid
    c.execute("UPDATE run SET state='running' WHERE id=?", (rid,))
    c.execute(
        "INSERT INTO run_summary VALUES (?,1,100,200,300,7,'{}',10,20,2,3,4000,0,'{}','t')",
        (rid,),
    )
    if final_state == "completed":
        c.execute("UPDATE run SET state='completed', completion_seq=? WHERE id=?", (seq, rid))
    elif final_state != "running":
        c.execute("UPDATE run SET state=? WHERE id=?", (final_state, rid))
    return rid


@st.composite
def scenarios(draw):
    n_keys = draw(st.integers(2, 3))
    size = draw(st.integers(0, 40))
    specs = draw(
        st.lists(
            st.tuples(
                st.sampled_from(STATES),
                st.sampled_from(["interactive", "generated"]),
                st.integers(0, n_keys - 1),
            ),
            min_size=size,
            max_size=size,
        )
    )
    # The schema allows at most one active (running/paused) run: keep the first, fail the rest.
    seen_active = False
    capped = []
    for state, origin, k in specs:
        if state in ("running", "paused"):
            if seen_active:
                state = "failed"
            seen_active = True
        capped.append((state, origin, k))
    specs = capped
    # Distinct random completion_seq values, one per run (used only if completed).
    seqs = draw(st.permutations(list(range(1, size + 1))))
    order = draw(st.permutations(list(range(size))))
    whatif_flags = draw(st.lists(st.booleans(), min_size=size, max_size=size))
    window = draw(st.integers(5, 20))
    key_idx = draw(st.integers(0, n_keys - 1))
    return n_keys, specs, seqs, order, whatif_flags, window, key_idx


def _build(db_path: Path, n_keys, specs, seqs, order):
    """Insert runs in ``order``; return (conn, {spec index: run id})."""
    c = sqlite3.connect(str(db_path))
    try:
        migrate(c)
        cfgs = [add_config(c, KEYS[i]) for i in range(n_keys)]
        ids: dict[int, str] = {}
        # add_run passes every non-planned run through 'running', so the single
        # active (running/paused) run must be inserted last to avoid 'one_active_run'.
        active = [i for i in order if specs[i][0] in ("running", "paused")]
        for i in [i for i in order if i not in active] + active:
            state, origin, k = specs[i]
            ids[i] = add_run(c, cfgs[k], final_state=state, seq=seqs[i], origin=origin)
    except BaseException:
        c.close()
        raise
    return c, ids


def _oracle(specs, seqs, ids, key_idx, window):
    eligible = [
        i for i, (state, _o, k) in enumerate(specs) if state == "completed" and k == key_idx
    ]
    eligible.sort(key=lambda i: seqs[i])
    return [ids[i] for i in eligible[-window:]], len(eligible)


@settings(max_examples=50, deadline=None, database=None)
@given(scenarios())
def test_comparable_history_selection(scenario) -> None:
    n_keys, specs, seqs, order, whatif_flags, window, key_idx = scenario
    size = len(specs)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        c, ids = _build(Path(tmp) / "h.sqlite3", n_keys, specs, seqs, list(range(size)))
        try:
            key = KEYS[key_idx]
            expected, m = _oracle(specs, seqs, ids, key_idx, window)
            before = HistoryRepo(c).comparable_history(key, window)

            assert list(before.run_ids) == expected
            assert before.used_count == min(window, m)

            by_id = {rid: i for i, rid in ids.items()}
            for rid, row in zip(before.run_ids, before.runs):
                state, origin, k = specs[by_id[rid]]
                assert state == "completed"
                assert k == key_idx
                assert row["origin"] == origin
                assert row["completion_seq"] == seqs[by_id[rid]]

            # Generated runs are included when they fall inside the window.
            expected_generated = [
                rid for rid in expected if specs[by_id[rid]][1] == "generated"
            ]
            assert [
                rid for rid in before.run_ids if specs[by_id[rid]][1] == "generated"
            ] == expected_generated

            # whatif_result rows never change the selection.
            kinds = itertools.cycle(["what_if", "replay"])
            for i, flag in enumerate(whatif_flags):
                if flag and specs[i][0] != "planned":
                    c.execute(
                        "INSERT INTO whatif_result VALUES (?,?,?,3,1,'{}','t')",
                        (f"w{next(_n)}", ids[i], next(kinds)),
                    )
            after = HistoryRepo(c).comparable_history(key, window)
            assert after == before
        finally:
            c.close()


@settings(max_examples=50, deadline=None, database=None)
@given(scenarios())
def test_comparable_history_independent_of_insertion_order(scenario) -> None:
    n_keys, specs, seqs, order, _flags, window, key_idx = scenario
    size = len(specs)
    key = KEYS[key_idx]
    with (
        tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t1,
        tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t2,
    ):
        c1, ids1 = _build(Path(t1) / "a.sqlite3", n_keys, specs, seqs, list(range(size)))
        try:
            c2, ids2 = _build(Path(t2) / "b.sqlite3", n_keys, specs, seqs, order)
        except BaseException:
            c1.close()
            raise
        try:
            h1 = HistoryRepo(c1).comparable_history(key, window)
            h2 = HistoryRepo(c2).comparable_history(key, window)
            assert [r["completion_seq"] for r in h1.runs] == [
                r["completion_seq"] for r in h2.runs
            ]
            assert [r["origin"] for r in h1.runs] == [r["origin"] for r in h2.runs]
            assert [r["completion_seq"] for r in h2.runs] == sorted(
                r["completion_seq"] for r in h2.runs
            )
            by2 = {rid: i for i, rid in ids2.items()}
            assert list(h2.run_ids) == _oracle(specs, seqs, ids2, key_idx, window)[0]
            assert all(specs[by2[rid]][0] == "completed" for rid in h2.run_ids)
        finally:
            c1.close()
            c2.close()
