"""Playback snapshot of a Timeline at a tick (Requirements 4.6-4.11, 8.7, 17.3, 17.4).

``snapshot(tl, t)`` is the state after all events at ticks <= t (the queried tick is
inclusive, so a release or correction finish at exactly ``t`` counts). A per-Timeline
index of sorted tick lists and prefix sums is built once, and every call is then a
handful of ``bisect`` lookups. Values are integers only.
"""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
from itertools import accumulate

from ghostshift.engine.config import CATEGORY_COUNT, SLOWDOWN_KIND
from ghostshift.engine.simulate import Timeline

LINE_RUNNING = "running"
LINE_SLOWDOWN = "slowdown"
LINE_STOPPED = "stopped"


@dataclass(frozen=True)
class BusyWorker:
    worker_id: int
    package_id: int
    start_ticks: int
    duration_ticks: int


@dataclass(frozen=True)
class Snapshot:
    t_ticks: int
    awaiting: int
    accepted: int
    queued: int
    in_service: int
    processed: int
    defects_detected: int
    by_category: tuple[int, ...]  # index c - 1 holds the count for Error_Category c
    corrections_completed: int
    work_discovered_ticks: int
    work_completed_ticks: int
    interruptions_started: int
    active_interruption_id: int | None
    line_state: str  # running | slowdown | stopped
    queue: tuple[int, ...]  # package IDs, FIFO order
    queue_length: int
    workers: tuple[BusyWorker, ...]  # busy workers only, ascending worker ID

    @property
    def state_counts(self) -> tuple[int, int, int, int]:
        return self.awaiting, self.accepted, self.queued, self.in_service


class _Index:
    """Sorted tick lists and prefix sums derived once from a Timeline."""

    def __init__(self, tl: Timeline) -> None:
        self.tl = tl
        clean_ticks: list[int] = []
        detect_ticks: list[int] = []
        defect_ids: list[int] = []
        start_ticks: list[int] = []  # FIFO: nondecreasing in detection order
        durations: list[int] = []
        cats: list[int] = []
        finishes: list[tuple[int, int]] = []  # (finish, duration)
        per_worker: dict[int, list[tuple[int, int, int, int]]] = {}
        for p in tl.packages:
            if p.category is None or p.duration_ticks is None:
                clean_ticks.append(p.release_tick)
                continue
            detect_ticks.append(p.release_tick)
            defect_ids.append(p.package_id)
            durations.append(p.duration_ticks)
            cats.append(p.category)
            if p.start is not None and p.finish is not None and p.worker is not None:
                start_ticks.append(p.start)
                finishes.append((p.finish, p.duration_ticks))
                per_worker.setdefault(p.worker, []).append(
                    (p.start, p.finish, p.package_id, p.duration_ticks)
                )
        clean_ticks.sort()
        finishes.sort()
        self.clean_ticks = clean_ticks
        self.detect_ticks = detect_ticks
        self.defect_ids = defect_ids
        self.start_ticks = start_ticks
        self.finish_ticks = [f for f, _d in finishes]
        self.discovered_prefix = [0, *accumulate(durations)]
        self.completed_prefix = [0, *accumulate(d for _f, d in finishes)]
        self.category_prefix = []
        for c in range(1, CATEGORY_COUNT + 1):
            self.category_prefix.append([0, *accumulate(1 if x == c else 0 for x in cats)])
        self.worker_rows = {w: sorted(rows) for w, rows in per_worker.items()}
        self.worker_starts = {w: [r[0] for r in rows] for w, rows in self.worker_rows.items()}
        self.interruptions = sorted(tl.interruptions, key=lambda i: (i.start, i.event_id))
        self.interruption_starts = [i.start for i in self.interruptions]


_CACHE_LIMIT = 8
_cache: dict[int, _Index] = {}


def _index(tl: Timeline) -> _Index:
    """Index for ``tl``. The entry keeps ``tl`` alive, so ``id(tl)`` cannot be reused."""
    found = _cache.get(id(tl))
    if found is not None and found.tl is tl:
        return found
    if len(_cache) >= _CACHE_LIMIT:
        _cache.pop(next(iter(_cache)))
    built = _Index(tl)
    _cache[id(tl)] = built
    return built


def accepted_at(tl: Timeline, t_ticks: int) -> int:
    """Accepted packages after all events at <= t_ticks (the tick itself is included)."""
    ix = _index(tl)
    return bisect_right(ix.clean_ticks, t_ticks) + bisect_right(ix.finish_ticks, t_ticks)


def snapshot(tl: Timeline, t_ticks: int) -> Snapshot:
    """State after all events at or before ``t_ticks`` (inclusive)."""
    ix = _index(tl)
    clean = bisect_right(ix.clean_ticks, t_ticks)
    detected = bisect_right(ix.detect_ticks, t_ticks)
    started = bisect_right(ix.start_ticks, t_ticks)
    completed = bisect_right(ix.finish_ticks, t_ticks)

    processed = clean + detected
    queue = tuple(ix.defect_ids[started:detected])

    workers: list[BusyWorker] = []
    for w in sorted(ix.worker_rows):
        pos = bisect_right(ix.worker_starts[w], t_ticks)
        if pos:
            start, finish, pkg, duration = ix.worker_rows[w][pos - 1]
            if finish > t_ticks:
                workers.append(BusyWorker(w, pkg, start, duration))

    begun = bisect_right(ix.interruption_starts, t_ticks)
    active_id: int | None = None
    line_state = LINE_RUNNING
    if begun:
        last = ix.interruptions[begun - 1]  # interruptions never overlap
        if t_ticks < last.end:
            active_id = last.event_id
            line_state = LINE_SLOWDOWN if last.kind == SLOWDOWN_KIND else LINE_STOPPED

    return Snapshot(
        t_ticks=t_ticks,
        awaiting=tl.package_count - processed,
        accepted=clean + completed,
        queued=detected - started,
        in_service=started - completed,
        processed=processed,
        defects_detected=detected,
        by_category=tuple(prefix[detected] for prefix in ix.category_prefix),
        corrections_completed=completed,
        work_discovered_ticks=ix.discovered_prefix[detected],
        work_completed_ticks=ix.completed_prefix[completed],
        interruptions_started=begun,
        active_interruption_id=active_id,
        line_state=line_state,
        queue=queue,
        queue_length=len(queue),
        workers=tuple(workers),
    )
