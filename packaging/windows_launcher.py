"""Standalone review launcher; the normal app.py and simulation remain unchanged.

Frozen assets are read from the bundle. All writable data belongs to the review
app's own per-user directory, never the developer's project database.
"""
from __future__ import annotations

import argparse
import json
import logging
import logging.handlers
import multiprocessing
import os
from pathlib import Path
import socket
import sqlite3
import sys
import tempfile
import threading
import time
import urllib.request
import webbrowser

FROZEN = bool(getattr(sys, "frozen", False))
ASSETS = Path(sys._MEIPASS) if FROZEN else Path(__file__).resolve().parents[1]
if not FROZEN:
    sys.path[:0] = [str(ASSETS / "backend"), str(ASSETS / "scripts")]


def data_directory(override: str | None = None) -> Path:
    if override:
        result = Path(override).expanduser().resolve()
    elif sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA")
        if not base:
            raise RuntimeError("Windows LOCALAPPDATA is missing.")
        result = Path(base) / "GhostShiftReview"
    else:
        result = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "GhostShiftReview"
    result = result.resolve()
    # An explicit override must never select the development app's data folder.
    protected = (ASSETS / "data").resolve()
    if result == protected or protected in result.parents:
        raise RuntimeError("The review launcher cannot use the development data directory.")
    result.mkdir(parents=True, exist_ok=True)
    return result


def configure_backend(data: Path):
    import ghostshift

    # Set these before importing modules that copy the constants. Migrations
    # locate schema files beside their own bundled module and need no patch.
    ghostshift.PROJECT_ROOT = ASSETS
    ghostshift.DATA_DIR = data
    from ghostshift.api.main import create_app

    return create_app


def seed_first_launch(db: Path, count: int) -> None:
    if db.exists() or count == 0:
        return
    from generate_production_history import generate

    print("Preparing six labeled sample simulation runs for the review workspace...", flush=True)
    # A failed first launch leaves no partially initialized live database.
    with tempfile.TemporaryDirectory(prefix=".initial-", dir=db.parent) as temp:
        staged = Path(temp) / "initial.sqlite3"
        code = generate(count, staged, 10, 20261128)
        if code:
            raise RuntimeError(f"Sample history could not be prepared (exit {code}).")
        conn = sqlite3.connect(staged)
        try:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            if conn.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise RuntimeError("The initial review database did not pass its integrity check.")
        finally:
            conn.close()
        os.replace(staged, db)


def acquire_lock(data: Path):
    lock = (data / "launcher.lock").open("a+b")
    if lock.tell() == 0:
        lock.write(b"0")
        lock.flush()
    lock.seek(0)
    try:
        if sys.platform == "win32":
            import msvcrt

            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        lock.close()
        return None
    return lock  # The OS releases the lock when this handle/process closes.


def existing_window(data: Path, no_browser: bool) -> bool:
    state_path = data / "launcher.json"
    for _ in range(100):
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
            port = int(state["port"])
            if not 1 <= port <= 65535:
                break
            url = f"http://127.0.0.1:{port}"
            with urllib.request.urlopen(url + "/api/desktop-status", timeout=0.3) as response:
                body = json.load(response)
            if body.get("review_app") == "GhostShiftReview" and state.get("pid") == body.get("pid"):
                if not no_browser:
                    webbrowser.open(url + "/#/warehouse")
                print("GhostShift is already running at " + url, flush=True)
                return True
        except (OSError, ValueError, KeyError):
            pass
        time.sleep(0.2)
    return False


def bind_loopback(preferred: int) -> socket.socket:
    for port in dict.fromkeys([preferred, 0]):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if sys.platform == "win32":
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            sock.bind(("127.0.0.1", port))
            sock.listen(128)
            return sock
        except OSError:
            sock.close()
    raise RuntimeError("A local port could not be opened.")


def build_info() -> dict:
    file = ASSETS / "review-build.json"
    return json.loads(file.read_text(encoding="utf-8")) if file.exists() else {"commit": "source-check"}


def library_info() -> dict:
    import numpy
    import scipy
    import sklearn
    import pydantic_core

    return {
        name: {"version": module.__version__, "file": str(Path(module.__file__).resolve())}
        for name, module in [("numpy", numpy), ("scipy", scipy), ("sklearn", sklearn), ("pydantic_core", pydantic_core)]
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="GhostShift Windows review application")
    parser.add_argument("--data-dir", help="separate review workspace (verification only)")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--empty", action="store_true", help="start a new workspace without sample history")
    args = parser.parse_args(argv)
    if not 0 <= args.port <= 65535:
        parser.error("port must be between 0 and 65535")
    if not (ASSETS / "frontend/dist/index.html").is_file():
        raise RuntimeError("The bundled interface is missing.")
    data = data_directory(args.data_dir)
    lock = acquire_lock(data)
    if lock is None:
        return 0 if existing_window(data, args.no_browser) else 1
    sock = None
    try:
        handler = logging.handlers.RotatingFileHandler(data / "launcher.log", maxBytes=1_000_000, backupCount=2, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
        logging.getLogger().addHandler(handler)
        create_app = configure_backend(data)
        seed_first_launch(data / "ghostshift.sqlite3", 0 if args.empty else 6)
        app = create_app(data / "ghostshift.sqlite3")

        @app.get("/api/desktop-status")
        def desktop_status():
            return {"review_app": "GhostShiftReview", "pid": os.getpid(), "frozen": FROZEN, "build": build_info(), "libraries": library_info(), "assets": str(ASSETS.resolve())}

        # create_app mounts the frontend at '/'. This wrapper-only route must
        # precede that catch-all mount, just like the original API routers.
        app.routes.insert(0, app.routes.pop())

        import uvicorn

        sock = bind_loopback(args.port)
        port = sock.getsockname()[1]
        url = f"http://127.0.0.1:{port}"
        state = {"port": port, "pid": os.getpid(), "build": build_info(), "ready": False}
        state_file = data / "launcher.json"
        state_file.write_text(json.dumps(state), encoding="utf-8")
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, workers=1, loop="asyncio", http="h11", ws="none", lifespan="on", log_level="info"))

        def open_when_ready():
            for _ in range(300):
                if server.should_exit:
                    return
                try:
                    with urllib.request.urlopen(url + "/api/health", timeout=0.3) as response:
                        if response.status == 200:
                            state["ready"] = True
                            state_file.write_text(json.dumps(state), encoding="utf-8")
                            print("GHOSTSHIFT READY: " + url + "/#/warehouse", flush=True)
                            print("Keep this launcher open. Close it or press Ctrl+C when finished.", flush=True)
                            if not args.no_browser:
                                webbrowser.open(url + "/#/warehouse")
                            return
                except OSError:
                    pass
                time.sleep(0.2)

        threading.Thread(target=open_when_ready, daemon=True).start()
        server.run(sockets=[sock])
        return 0 if server.started else 1
    finally:
        if sock is not None:
            sock.close()
        lock.close()


if __name__ == "__main__":
    multiprocessing.freeze_support()
    for variable in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ.setdefault(variable, "1")
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(0)
    except Exception:
        import traceback

        traceback.print_exc()
        if sys.stdin is not None and sys.stdin.isatty():
            input("GhostShift could not start. Press Enter to close this window.")
        raise SystemExit(1)
