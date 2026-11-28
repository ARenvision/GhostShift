"""Test-only server for the Playwright viewport tests (task 20.1).

Starts the real app on 127.0.0.1 against an isolated database. It never touches
``<project>/data`` and never builds the frontend. The database file is deleted and
re-created on every start, then seeded with generated history (task 19.1 script)
before the server begins listening, so ``/api/health`` answers only after seeding.

Usage (project interpreter):

    .venv\\Scripts\\python.exe scripts\\e2e_server.py --port 8766 --db <tmp>\\e2e.sqlite3
    .venv\\Scripts\\python.exe scripts\\e2e_server.py --port 8768 --db <tmp>\\copy.sqlite3 --copy-from <src.sqlite3>
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "backend"))
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

HOST = "127.0.0.1"
DEFAULT_E2E_PORT = 8766
PRODUCTION_PORT = 8765
SEED_COUNT = 6
SEED_BASE = 1


def _remove_db(path: Path) -> None:
    for suffix in ("", "-wal", "-shm", "-journal"):
        Path(str(path) + suffix).unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="e2e_server.py")
    parser.add_argument("--port", type=int, default=DEFAULT_E2E_PORT)
    parser.add_argument("--db", required=True, help="isolated database path (never <project>/data)")
    parser.add_argument(
        "--seed-count", type=int, default=None,
        help="generated runs to seed (default 6); 0 starts with an empty history (first-run tests)",
    )
    parser.add_argument(
        "--copy-from", default=None, metavar="PATH",
        help="copy this SQLite file (opened read-only) into --db instead of seeding",
    )
    args = parser.parse_args(argv)

    db_path = Path(args.db).resolve()
    copy_src = Path(args.copy_from).resolve() if args.copy_from else None
    if copy_src is not None:
        if args.seed_count is not None:
            print("--copy-from cannot be combined with --seed-count.", file=sys.stderr)
            return 2
        if not copy_src.is_file():
            print(f"--copy-from source is not a file: {copy_src}", file=sys.stderr)
            return 2
        if copy_src == db_path:
            print("--copy-from source must differ from --db.", file=sys.stderr)
            return 2
    seed_count = SEED_COUNT if args.seed_count is None else args.seed_count
    if args.port == PRODUCTION_PORT:
        print("Refusing to use the production port 8765.", file=sys.stderr)
        return 2
    if (PROJECT_ROOT / "data") in db_path.parents:
        print("Refusing to use a database under <project>/data.", file=sys.stderr)
        return 2

    db_path.parent.mkdir(parents=True, exist_ok=True)
    _remove_db(db_path)

    if seed_count < 0:
        print("--seed-count must be 0 or more.", file=sys.stderr)
        return 2
    if copy_src is not None:
        src = sqlite3.connect(f"file:{copy_src.as_posix()}?mode=ro", uri=True)
        dst = sqlite3.connect(str(db_path))
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
    elif seed_count > 0:
        import generate_production_history as gen

        code = gen.main(
            ["--count", str(seed_count), "--seed-base", str(SEED_BASE), "--db", str(db_path)],
            venv_check=False,
        )
        if code != 0:
            print(f"Seeding failed with exit code {code}.", file=sys.stderr)
            return code

    import uvicorn

    from ghostshift.api.main import create_app

    try:
        uvicorn.run(create_app(db_path), host=HOST, port=args.port, log_level="warning")
    finally:
        _remove_db(db_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
