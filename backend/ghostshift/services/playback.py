"""Playback_Snapshot builder and event serving (task 12.5).

Requirements 10.8, 11.16, 11.17, 17.5, 17.9, 17.11, 27.1. Implements the Reveal rule
(design.md, DDR-13): only events with ``seq <= event_cursor`` (the committed cursor)
are returned, and nothing about unreached packages or ``T_finish`` is exposed.
"""

from __future__ import annotations

import sqlite3
from bisect import bisect_right
from typing import Any

from ghostshift.engine.simulate import (
    InterruptionRecord,
    PackageRecord,
    Timeline,
    TimelineEvent,
)
from ghostshift.engine.snapshot import snapshot as engine_snapshot
from ghostshift.persistence.repositories import RunRepo, TimelineRepo
from ghostshift.persistence.timeline_mapping import KIND_MAP, PHASE_MAP

SNAPSHOT_EVENT_LIMIT = 400

_PHASE_BACK = {v: k for k, v in PHASE_MAP.items()}
_KIND_BACK = {v: k for k, v in KIND_MAP.items()}

# (run_id, realization_hash) -> Timeline. A restarted or different run never collides.
_TIMELINES: dict[tuple[str, str], Timeline] = {}
_CACHE_LIMIT = 4
# (run_id, realization_hash) -> {package_id: category} for defective packages.
_CATEGORIES: dict[tuple[str, str], dict[int, int]] = {}


class PlaybackError(Exception):
    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(f"{code}: {message}" if message else code)
        self.code = code


def clear_cache() -> None:
    _TIMELINES.clear()
    _CATEGORIES.clear()


def _run_row(conn: sqlite3.Connection, run_id: str) -> sqlite3.Row:
    run = RunRepo(conn).get(run_id)
    if run is None:
        raise PlaybackError("RUN_NOT_FOUND", run_id)
    return run


def load_timeline(conn: sqlite3.Connection, run_id: str) -> Timeline:
    """Timeline rebuilt from stored package, interruption and event rows (cached)."""
    run = _run_row(conn, run_id)
    if run["realization_hash"] is None:
        raise PlaybackError("RUN_NOT_STARTED", run_id)
    key = (run_id, run["realization_hash"])
    found = _TIMELINES.get(key)
    if found is not None:
        return found

    repo = TimelineRepo(conn)
    packages = tuple(
        PackageRecord(
            r["package_id"], r["release_ticks"], r["category"], r["duration_ticks"],
            r["worker_id"], r["start_ticks"], r["finish_ticks"],
        )
        for r in repo.list_packages(run_id)
    )
    interruptions = tuple(
        InterruptionRecord(
            r["event_id"], r["kind"], r["checkpoint_package"], r["start_ticks"],
            r["end_ticks"], r["duration_ticks"], r["delay_ticks"],
        )
        for r in repo.list_interruptions(run_id)
    )
    events = tuple(
        TimelineEvent(
            r["seq"], r["time_ticks"], _PHASE_BACK[r["phase"]], _KIND_BACK[r["kind"]],
            r["package_id"], r["worker_id"], r["interruption_event_id"],
        )
        for r in conn.execute(
            "SELECT * FROM run_event WHERE run_id = ? ORDER BY seq", (run_id,)
        )
    )
    workers = {p.worker for p in packages if p.worker is not None}
    t_line = max((p.release_tick for p in packages), default=0)
    t_finish = max([t_line, *(p.finish for p in packages if p.finish is not None)])
    tl = Timeline(
        package_count=len(packages),
        workers=len(workers),
        packages=packages,
        events=events,
        interruptions=interruptions,
        t_line=t_line,
        t_finish=t_finish,
        correction_load=sum(p.duration_ticks or 0 for p in packages),
    )
    if len(_TIMELINES) >= _CACHE_LIMIT:
        _TIMELINES.pop(next(iter(_TIMELINES)))
    _TIMELINES[key] = tl
    return tl


def cursor_for_tick(timeline: Timeline, tick: int) -> int:
    """Highest event seq with time <= tick (inclusive); 0 when none."""
    idx = bisect_right(timeline.events, tick, key=lambda e: e.tick)
    return timeline.events[idx - 1].seq if idx else 0


def _category_map(conn: sqlite3.Connection, run_id: str, realization_hash: str) -> dict[int, int]:
    """package_id -> Error_Category for defective packages (one query per run, cached)."""
    key = (run_id, realization_hash)
    found = _CATEGORIES.get(key)
    if found is None:
        found = {
            r["package_id"]: r["category"]
            for r in conn.execute(
                "SELECT package_id, category FROM package "
                "WHERE run_id = ? AND category IS NOT NULL",
                (run_id,),
            )
        }
        if len(_CATEGORIES) >= _CACHE_LIMIT:
            _CATEGORIES.pop(next(iter(_CATEGORIES)))
        _CATEGORIES[key] = found
    return found


def _event_dicts(
    conn: sqlite3.Connection, run: sqlite3.Row, rows: list[sqlite3.Row]
) -> list[dict[str, Any]]:
    """Single path for every public event dict. ``category`` is set only on
    ``defect_detected`` events (the package's Error_Category) and is None otherwise."""
    cats = (
        _category_map(conn, run["id"], run["realization_hash"])
        if run["realization_hash"] and any(r["kind"] == "defect_detected" for r in rows)
        else {}
    )
    return [
        {
            "seq": r["seq"],
            "time_ticks": r["time_ticks"],
            "phase": r["phase"],
            "kind": r["kind"],
            "package_id": r["package_id"],
            "worker_id": r["worker_id"],
            "interruption_event_id": r["interruption_event_id"],
            "category": cats.get(r["package_id"]) if r["kind"] == "defect_detected" else None,
        }
        for r in rows
    ]


def events_after(conn: sqlite3.Connection, run_id: str, after_seq: int) -> list[dict[str, Any]]:
    """Events with after_seq < seq <= committed event_cursor, ordered by seq."""
    run = _run_row(conn, run_id)
    cursor = run["event_cursor"] or 0
    ticks = run["clock_ticks"] or 0
    rows = TimelineRepo(conn).events_after(run_id, after_seq, ticks)
    return _event_dicts(conn, run, [r for r in rows if r["seq"] <= cursor])


def build_snapshot(conn: sqlite3.Connection, run_id: str) -> dict[str, Any]:
    """Playback_Snapshot at the committed clock position."""
    run = _run_row(conn, run_id)
    tl = load_timeline(conn, run_id)
    ticks = run["clock_ticks"] or 0
    cursor = run["event_cursor"] or 0
    s = engine_snapshot(tl, ticks)
    recent = conn.execute(
        "SELECT * FROM run_event WHERE run_id = ? AND seq <= ? ORDER BY seq DESC LIMIT ?",
        (run_id, cursor, SNAPSHOT_EVENT_LIMIT),
    ).fetchall()
    return {
        "run_id": run_id,
        "epoch": run["recovery_epoch"],
        "sample_id": run["sample_id"],
        "clock_ticks": ticks,
        "event_cursor": cursor,
        "state": run["state"],
        "speed": run["playback_speed"],
        "counters": {
            "awaiting": s.awaiting,
            "accepted": s.accepted,
            "queued": s.queued,
            "in_service": s.in_service,
            "processed": s.processed,
            "defects_detected": s.defects_detected,
            "by_category": list(s.by_category),
            "corrections_completed": s.corrections_completed,
            "interruptions_started": s.interruptions_started,
        },
        "queue": {"length": s.queue_length, "package_ids": list(s.queue)},
        "workers": [
            {
                "worker_id": w.worker_id,
                "package_id": w.package_id,
                "start_ticks": w.start_ticks,
                "duration_ticks": w.duration_ticks,
            }
            for w in s.workers
        ],
        "line": {
            "state": s.line_state,
            "active_interruption_id": s.active_interruption_id,
        },
        "events": _event_dicts(conn, run, list(reversed(recent))),
    }
