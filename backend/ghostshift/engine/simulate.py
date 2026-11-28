"""Four-phase discrete-event simulation (Requirements 4, 6, 7, 23, 29; DDR-8).

All values are integer ticks. ``simulate`` is pure: the same input gives the same
``Timeline``. Line timing uses a work ledger: package k is released when
cumulative line work reaches ``line_interval_ticks * k``. A slowdown at speed n/d
takes d/n wall ticks per work tick and keeps partial progress. A full stop
releases nothing. Package release and Inspection are the same instant.

Event_Phases at each instant:
  (a) complete corrections (ascending worker ID), then end interruptions
      (ascending event ID);
  (b) releases and Inspection (ascending package ID);
  (c) begin interruptions triggered by a package released in (b);
  (d) assign the queue head to the lowest idle worker.
"""

from __future__ import annotations

from dataclasses import dataclass

from ghostshift.engine.config import (
    SLOWDOWN_KIND,
    InterruptionSpec,
    Realization,
    ScenarioSpec,
    slowdown_work_ticks,
)

PHASE_A, PHASE_B, PHASE_C, PHASE_D = 1, 2, 3, 4

EV_CORRECTION_COMPLETE = "correction_complete"
EV_INTERRUPTION_END = "interruption_end"
EV_PACKAGE_ACCEPTED = "package_accepted"
EV_DEFECT_DETECTED = "defect_detected"
EV_INTERRUPTION_BEGIN = "interruption_begin"
EV_CORRECTION_START = "correction_start"


@dataclass(frozen=True)
class PackageRecord:
    package_id: int
    release_tick: int
    category: int | None  # None when unaffected
    duration_ticks: int | None
    worker: int | None
    start: int | None
    finish: int | None

    @property
    def affected(self) -> bool:
        return self.category is not None


@dataclass(frozen=True)
class TimelineEvent:
    seq: int  # 1-based position in the ordered event list
    tick: int
    phase: int  # PHASE_A..PHASE_D
    type: str
    package_id: int | None = None
    worker_id: int | None = None
    interruption_id: int | None = None


@dataclass(frozen=True)
class InterruptionRecord:
    event_id: int
    kind: str
    checkpoint_package: int
    start: int
    end: int
    elapsed_ticks: int  # wall duration of the interruption
    delay_ticks: int  # full stop: elapsed; slowdown: equivalent loss (elapsed - work)


@dataclass(frozen=True)
class Timeline:
    package_count: int
    workers: int
    packages: tuple[PackageRecord, ...]  # index i is package i + 1
    events: tuple[TimelineEvent, ...]
    interruptions: tuple[InterruptionRecord, ...]
    t_line: int
    t_finish: int
    correction_load: int  # L: sum of correction durations, in ticks


def state_counts_at(tl: Timeline, t_ticks: int) -> tuple[int, int, int, int]:
    """(awaiting Inspection, accepted, queued, in service) after all events at <= t."""
    awaiting = accepted = queued = in_service = 0
    for p in tl.packages:
        if p.release_tick > t_ticks:
            awaiting += 1
        elif p.category is None:
            accepted += 1
        elif p.finish is not None and p.finish <= t_ticks:
            accepted += 1
        elif p.start is not None and p.start <= t_ticks:
            in_service += 1
        else:
            queued += 1
    return awaiting, accepted, queued, in_service


def simulate(spec: ScenarioSpec, real: Realization, workers: int | None = None) -> Timeline:
    """Run the discrete-event simulation; ``workers`` overrides correction_workers."""
    r = spec.correction_workers if workers is None else workers
    if r < 1:
        raise ValueError("workers must be at least 1")
    n = spec.package_count
    interval = spec.line_interval_ticks
    num = spec.slowdown_speed.numerator
    den = spec.slowdown_speed.denominator

    defects = {d.package_id: d for d in real.defects}
    by_checkpoint: dict[int, list[InterruptionSpec]] = {}
    for item in sorted(real.interruptions, key=lambda i: i.event_id):
        by_checkpoint.setdefault(item.checkpoint_package, []).append(item)

    # Line state (work ledger).
    mode = "running"  # running | slowdown | stopped
    ref_t = 0
    ref_w = 0
    next_k = 1
    active: tuple[InterruptionSpec, int, int] | None = None  # spec, start, end

    queue: list[tuple[int, int]] = []  # FIFO of (arrival, package_id)
    queue_head = 0
    busy: list[tuple[int, int] | None] = [None] * (r + 1)  # worker -> (until, package)

    release_tick: dict[int, int] = {}
    assign: dict[int, tuple[int, int, int]] = {}  # package -> (worker, start, finish)
    events: list[TimelineEvent] = []
    records: list[InterruptionRecord] = []

    def emit(tick: int, phase: int, type_: str, **ids: int) -> None:
        events.append(TimelineEvent(len(events) + 1, tick, phase, type_, **ids))

    def work_at(t: int) -> int:
        if mode == "stopped":
            return ref_w
        if mode == "running":
            return ref_w + (t - ref_t)
        return ref_w + (t - ref_t) * num // den

    def next_release() -> int | None:
        if mode == "stopped" or next_k > n:
            return None
        remaining = interval * next_k - ref_w
        if mode == "running":
            return ref_t + remaining
        return ref_t + -(-remaining * den // num)

    while True:
        candidates = [next_release()]
        candidates.extend(b[0] for b in busy if b is not None)
        if active is not None:
            candidates.append(active[2])
        times = [c for c in candidates if c is not None]
        if not times:
            break
        t = min(times)

        # Phase (a): corrections by worker ID, then interruption ends.
        for w in range(1, r + 1):
            slot = busy[w]
            if slot is not None and slot[0] == t:
                emit(t, PHASE_A, EV_CORRECTION_COMPLETE, package_id=slot[1], worker_id=w)
                busy[w] = None
        if active is not None and active[2] == t:
            item, start, _end = active
            if item.kind == SLOWDOWN_KIND:
                ref_w = ref_w + slowdown_work_ticks(item.duration_ticks, spec.slowdown_speed)
            ref_t = t
            mode = "running"
            active = None
            emit(t, PHASE_A, EV_INTERRUPTION_END, interruption_id=item.event_id)

        # Phase (b): releases and Inspection in ascending package ID.
        released: list[int] = []
        while next_release() == t:
            k = next_k
            next_k += 1
            released.append(k)
            release_tick[k] = t
            if k in defects:
                queue.append((t, k))
                emit(t, PHASE_B, EV_DEFECT_DETECTED, package_id=k)
            else:
                emit(t, PHASE_B, EV_PACKAGE_ACCEPTED, package_id=k)

        # Phase (c): interruptions triggered by packages released in (b).
        for k in released:
            for item in by_checkpoint.get(k, ()):
                if active is not None or mode != "running" or ref_t > t:
                    raise ValueError(f"interruption {item.event_id} overlaps another")
                ref_w = work_at(t)
                ref_t = t
                mode = "slowdown" if item.kind == SLOWDOWN_KIND else "stopped"
                active = (item, t, t + item.duration_ticks)
                emit(t, PHASE_C, EV_INTERRUPTION_BEGIN, package_id=k, interruption_id=item.event_id)
                if item.kind == SLOWDOWN_KIND:
                    work = slowdown_work_ticks(item.duration_ticks, spec.slowdown_speed)
                    delay = item.duration_ticks - work
                else:
                    delay = item.duration_ticks
                records.append(
                    InterruptionRecord(
                        item.event_id,
                        item.kind,
                        k,
                        t,
                        t + item.duration_ticks,
                        item.duration_ticks,
                        delay,
                    )
                )

        # Phase (d): FIFO queue head to the lowest idle worker.
        for w in range(1, r + 1):
            if queue_head >= len(queue):
                break
            if busy[w] is None:
                _arrival, pkg = queue[queue_head]
                queue_head += 1
                finish = t + defects[pkg].duration_ticks
                busy[w] = (finish, pkg)
                assign[pkg] = (w, t, finish)
                emit(t, PHASE_D, EV_CORRECTION_START, package_id=pkg, worker_id=w)

    packages: list[PackageRecord] = []
    for k in range(1, n + 1):
        d = defects.get(k)
        a = assign.get(k)
        packages.append(
            PackageRecord(
                k,
                release_tick[k],
                None if d is None else d.category,
                None if d is None else d.duration_ticks,
                None if a is None else a[0],
                None if a is None else a[1],
                None if a is None else a[2],
            )
        )

    t_line = release_tick[n]
    t_finish = max(t_line, max((v[2] for v in assign.values()), default=0))
    load = sum(d.duration_ticks for d in real.defects)
    return Timeline(
        package_count=n,
        workers=r,
        packages=tuple(packages),
        events=tuple(events),
        interruptions=tuple(records),
        t_line=t_line,
        t_finish=t_finish,
        correction_load=load,
    )
