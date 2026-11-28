"""Engine Timeline -> schema row mapping (shared by Run start and tests).

Requirements 5.2, 11.4. Engine phases 1..4 are stored as a..d, and a few event
type names differ between the engine and the schema.
"""

from __future__ import annotations

from typing import Any, Iterable

PHASE_MAP = {1: "a", 2: "b", 3: "c", 4: "d"}
KIND_MAP = {
    "package_accepted": "release_inspect",
    "defect_detected": "defect_detected",
    "correction_start": "correction_start",
    "correction_complete": "correction_end",
    "interruption_begin": "interruption_start",
    "interruption_end": "interruption_end",
}


def package_rows(run_id: str, packages: Iterable[Any]) -> list[dict[str, Any]]:
    return [
        {
            "run_id": run_id, "package_id": p.package_id,
            "release_ticks": p.release_tick, "category": p.category,
            "duration_ticks": p.duration_ticks, "worker_id": p.worker,
            "start_ticks": p.start, "finish_ticks": p.finish,
        }
        for p in packages
    ]


def interruption_rows(run_id: str, interruptions: Iterable[Any]) -> list[dict[str, Any]]:
    return [
        {
            "run_id": run_id, "event_id": i.event_id,
            "checkpoint_package": i.checkpoint_package, "kind": i.kind,
            "duration_ticks": i.elapsed_ticks, "start_ticks": i.start,
            "end_ticks": i.end, "delay_ticks": i.delay_ticks,
        }
        for i in interruptions
    ]


def event_rows(run_id: str, events: Iterable[Any]) -> list[dict[str, Any]]:
    return [
        {
            "run_id": run_id, "seq": e.seq, "time_ticks": e.tick,
            "phase": PHASE_MAP[e.phase], "kind": KIND_MAP[e.type],
            "package_id": e.package_id, "worker_id": e.worker_id,
            "interruption_event_id": e.interruption_id, "payload_json": None,
        }
        for e in events
    ]
