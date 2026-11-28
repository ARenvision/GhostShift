"""API-boundary view of the Playback_Snapshot (design.md, "Playback_Snapshot payload").

``services.playback.build_snapshot`` keeps its internal shape. Every public emission of a
snapshot goes through ``public_snapshot`` so the shapes cannot drift: ``GET /api/runs/{id}``,
``GET /api/runs/{id}/snapshot`` and the 409 ``CURSOR_AHEAD`` details. The SSE ``snapshot``
and ``reset`` messages (task 15.4) MUST use this same adapter.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from ghostshift.persistence.repositories import RunRepo
from ghostshift.services.playback import build_snapshot


def public_snapshot(internal: dict[str, Any]) -> dict[str, Any]:
    c = internal["counters"]
    return {
        "run_id": internal["run_id"],
        "state": internal["state"],
        "epoch": internal["epoch"],
        "sample_id": internal["sample_id"],
        "clock_ticks": internal["clock_ticks"],
        "event_cursor": internal["event_cursor"],
        "speed": internal["speed"],
        "counters": {
            "awaiting_inspection": c["awaiting"],
            "accepted": c["accepted"],
            "queued": c["queued"],
            "in_service": c["in_service"],
            "processed": c["processed"],
            "defects_detected": c["defects_detected"],
            "corrections_completed": c["corrections_completed"],
            "interruptions_started": c["interruptions_started"],
            "by_category": {str(i): n for i, n in enumerate(c["by_category"], start=1)},
        },
        "line": {
            "mode": internal["line"]["state"],
            "interruption_event_id": internal["line"]["active_interruption_id"],
        },
        "queue": list(internal["queue"]["package_ids"]),
        "workers": [dict(w) for w in internal["workers"]],
        "recent_events": [dict(e) for e in internal["events"]],
    }


def committed_snapshot(conn: sqlite3.Connection, run_id: str, run_row: Any = None) -> dict[str, Any] | None:
    """Public snapshot at the committed position; None for a planned Run (no Realization)."""
    row = run_row if run_row is not None else RunRepo(conn).get(run_id)
    if row is None or not row["realization_hash"]:
        return None
    return public_snapshot(build_snapshot(conn, run_id))
