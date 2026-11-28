"""Generate Generated_Production_Runs into the project database (task 19.1).

Requirements 11.21, 12.11, 22.7, 10.4, 10.7.

Each Run goes through the same service path as the interface: create a Plan with
both forecasts (T1), start it (T2), then immediately finish and complete it (T3).
The Run's origin is ``generated`` and the interface labels it
"simulation run (generated)". Every forecast is made before its Run starts, from
the history that exists at that point, so later runs see earlier generated runs.

Usage (the project interpreter is required; the script does not re-exec):

    .venv\\Scripts\\python.exe scripts\\generate_production_history.py [--count N]
        [--window W] [--seed-base S] [--db PATH]

IMPORTANT: do not run this while the server has an Active_Run. The script refuses
to start when a running or paused Run exists, and it never cancels or alters user
runs. It may run outside the API process (stop the server or leave it idle). It
writes only to the database.

Exit codes: 0 success, 1 failure, 2 wrong interpreter or bad arguments,
3 refused because an Active_Run exists.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
VENV_PYTHON = PROJECT_ROOT / ".venv" / "Scripts" / "python.exe"
sys.path.insert(0, str(PROJECT_ROOT / "backend"))

DEFAULT_COUNT = 10
MAX_COUNT = 50
DEFAULT_WINDOW = 5
MIN_WINDOW, MAX_WINDOW = 5, 20

EXIT_OK, EXIT_FAILURE, EXIT_USAGE, EXIT_ACTIVE_RUN = 0, 1, 2, 3


def _same_interpreter(current: str | Path, target: str | Path) -> bool:
    return os.path.normcase(os.path.abspath(str(current))) == os.path.normcase(
        os.path.abspath(str(target))
    )


def _bounded(low: int, high: int):
    def parse(text: str) -> int:
        value = int(text)
        if not low <= value <= high:
            raise argparse.ArgumentTypeError(f"must be between {low} and {high}")
        return value

    return parse


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="generate_production_history.py",
        description="Generate completed simulation runs (origin 'generated') into the database.",
    )
    parser.add_argument("--count", type=_bounded(1, MAX_COUNT), default=DEFAULT_COUNT)
    parser.add_argument("--db", default=None, help="database path (default: project data dir)")
    parser.add_argument("--seed-base", type=int, default=None,
                        help="run i uses root seed seed_base + i (reproducible demos)")
    parser.add_argument("--window", type=_bounded(MIN_WINDOW, MAX_WINDOW), default=DEFAULT_WINDOW)
    return parser


def _plan_basis(plans, window: int):
    """Create the Plan, preferring the neural basis, then baseline, then entered."""
    from ghostshift.engine.units import IDEAL_LINE_TICKS, ticks_to_minutes_float
    from ghostshift.services.plans import PlanError

    for basis in ("neural", "baseline"):
        try:
            return plans.create_plan(window, basis, origin="generated")
        except PlanError as exc:
            if exc.code != "BASIS_UNAVAILABLE":
                raise
    # Neither forecast is available yet (too little history): nominal entered targets.
    entered = {
        "defect_count": 150.0,
        "correction_effort_min": 0.0,
        "full_stop_min": 0.0,
        "slowdown_loss_min": 0.0,
        "finish_min": ticks_to_minutes_float(IDEAL_LINE_TICKS),
    }
    return plans.create_plan(window, "entered", entered, origin="generated")


def generate(count: int, db_path, window: int, seed_base: int | None, out=print) -> int:
    """Generate ``count`` runs. Returns an exit code."""
    from ghostshift.engine.units import ticks_to_minutes
    from ghostshift.persistence.db import connect
    from ghostshift.persistence.repositories import RunRepo
    from ghostshift.services.plans import PlanService
    from ghostshift.services.runs import RunService

    conn = connect(db_path)
    try:
        active = RunRepo(conn).get_active()
        if active is not None:
            print(
                f"Refusing to run: Active_Run {active['id']} exists ({active['state']}). "
                "Finish or cancel it in the interface first; this script never alters user runs.",
                file=sys.stderr,
            )
            return EXIT_ACTIVE_RUN

        plans = PlanService(conn)
        counter = {"i": 0}
        seed_source = None
        if seed_base is not None:
            seed_source = lambda: seed_base + counter["i"]  # noqa: E731
        runs = RunService(conn, seed_source=seed_source) if seed_source else RunService(conn)

        generated = 0
        total_defects = 0
        for i in range(count):
            counter["i"] = i
            created = _plan_basis(plans, window)  # T1: forecasts before execution
            run_id = created["run_id"]
            try:
                runs.start(run_id)  # T2
                runs.finish(run_id)  # T3 (finish then complete)
            except BaseException:
                try:
                    if RunRepo(conn).get(run_id)["state"] == "planned":
                        runs.cancel(run_id)  # our own unstarted run only
                except Exception:
                    pass
                raise
            row = conn.execute(
                "SELECT r.origin, s.defect_count, s.t_finish_ticks FROM run r "
                "JOIN run_summary s ON s.run_id = r.id WHERE r.id = ?",
                (run_id,),
            ).fetchone()
            finish_min = ticks_to_minutes(row["t_finish_ticks"])
            out(
                f"run {run_id} origin={row['origin']} defects={row['defect_count']} "
                f"finish_min={float(finish_min):.1f}"  # float-ok: display
            )
            generated += 1
            total_defects += row["defect_count"]
        out(f"generated {generated} simulation run(s) (generated); total defects {total_defects}")
        return EXIT_OK
    finally:
        conn.close()


def main(argv: list[str] | None = None, *, venv_check: bool = True) -> int:
    """Entry point. ``venv_check=False`` lets tests bypass the interpreter check."""
    if venv_check and not _same_interpreter(sys.executable, VENV_PYTHON):
        print(
            "Run this script with the project interpreter:\n"
            f"  {VENV_PYTHON} {Path(__file__).resolve()} [options]",
            file=sys.stderr,
        )
        return EXIT_USAGE
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as exc:
        return EXIT_USAGE if exc.code else EXIT_OK

    try:
        from ghostshift.persistence.db import default_db_path

        db_path = args.db if args.db is not None else default_db_path()
        return generate(args.count, db_path, args.window, args.seed_base)
    except Exception as exc:  # noqa: BLE001 - report any failure with a non-zero exit
        print(f"Generation failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return EXIT_FAILURE


if __name__ == "__main__":
    sys.exit(main())
