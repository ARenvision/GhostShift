r"""Backend sample-commit timing at the Demo speed (Requirement 30.19, task 22.8).

Plays one full Run at 500x through the real RunClock against a temporary SQLite database. A fake
wall clock advances one sample interval (0.25 s) per sample, so the clock sees exactly the cadence
of the live app; each tick_once (accrue, commit of clock_ticks/event_cursor/sample_id, notify) is
timed with perf_counter. The plan uses entered targets (measurement inputs only, not forecasts).
Prints one JSON line. Usage: .venv\Scripts\python.exe scripts\measure_playback.py
"""

from __future__ import annotations

import json
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from ghostshift.engine.units import TICKS_PER_SECOND  # noqa: E402
from ghostshift.persistence.db import connect  # noqa: E402
from ghostshift.services import playback  # noqa: E402
from ghostshift.services.clock import DEMO_SPEED, SAMPLE_INTERVAL_SECONDS, RunClock  # noqa: E402
from ghostshift.services.plans import PlanService  # noqa: E402
from ghostshift.services.runs import RunService  # noqa: E402

TARGETS = {
    "defect_count": 150,
    "correction_effort_min": 525,
    "full_stop_min": 0,
    "slowdown_loss_min": 0,
    "finish_min": 470,
}


class StepTime:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def main() -> int:
    with tempfile.TemporaryDirectory() as d:
        conn = connect(Path(d) / "measure.sqlite3")
        try:
            ids = PlanService(conn, None).create_plan(5, "entered", TARGETS)
            RunService(conn).start(ids["run_id"])
            ft = StepTime()
            clock = RunClock(conn, time_source=ft)
            clock.start(ids["run_id"], run_task=False)
            clock.set_speed(DEMO_SPEED, ft.now)
            tl = playback.load_timeline(conn, ids["run_id"])
            durations: list[float] = []
            while True:
                ft.now += SAMPLE_INTERVAL_SECONDS
                t0 = time.perf_counter()
                sample = clock.tick_once(ft.now)
                durations.append((time.perf_counter() - t0) * 1000.0)
                if sample is None or sample["clock_ticks"] >= tl.t_finish:
                    break
            t0 = time.perf_counter()
            RunService(conn).complete(ids["run_id"])
            complete_ms = (time.perf_counter() - t0) * 1000.0
        finally:
            conn.close()
    result = {
        "speed": DEMO_SPEED,
        "t_finish_ticks": tl.t_finish,
        "events": len(tl.events),
        "samples": len(durations),
        "expected_wall_seconds": tl.t_finish / (DEMO_SPEED * TICKS_PER_SECOND),
        "sampled_wall_seconds": len(durations) * SAMPLE_INTERVAL_SECONDS,
        "commit_ms_mean": round(statistics.fmean(durations), 3),
        "commit_ms_p95": round(sorted(durations)[int(0.95 * (len(durations) - 1))], 3),
        "commit_ms_max": round(max(durations), 3),
        "completion_ms": round(complete_ms, 1),
    }
    print("MEASURE " + json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
