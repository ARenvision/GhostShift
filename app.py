"""GhostShift launcher (task 16.1, DDR-11, Requirement 19).

``python app.py`` hands off to the project venv interpreter when needed, checks the
port and the prebuilt frontend, starts uvicorn, waits for ``/api/health``, then opens
the browser. Launch never builds the frontend and never runs npm.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
DATA_DIR = PROJECT_ROOT / "data"
VENV_PYTHON = PROJECT_ROOT / ".venv" / "Scripts" / "python.exe"
DIST_INDEX = PROJECT_ROOT / "frontend" / "dist" / "index.html"
REEXEC_VAR = "GHOSTSHIFT_REEXEC"
HOST = "127.0.0.1"
DEFAULT_PORT = 8765

SETUP_COMMANDS = (
    "python -m venv .venv",
    r".venv\Scripts\python.exe -m pip install --require-hashes -r requirements.lock.txt",
    "cd frontend",
    "npm ci",
    "npm run build",
)

EXIT_SETUP = 2


def missing_venv_message() -> str:
    lines = ["The project virtual environment (.venv) was not found. Run the one-time setup:"]
    lines += [f"  {cmd}" for cmd in SETUP_COMMANDS]
    return "\n".join(lines)


def missing_build_message() -> str:
    return (
        "The frontend has not been built. Run the one-time setup: "
        "cd frontend, npm ci, npm run build."
    )


def port_conflict_message(port: int) -> str:
    return (
        f"Port {port} is already in use. Close the program using it, or set "
        "GHOSTSHIFT_PORT to a free port and run again."
    )


def resolve_port(env: dict[str, str] | None = None) -> int:
    env = os.environ if env is None else env
    raw = env.get("GHOSTSHIFT_PORT")
    if raw is None or not raw.strip():
        return DEFAULT_PORT
    return int(raw)


def same_interpreter(current: str | Path, target: str | Path) -> bool:
    return os.path.normcase(os.path.abspath(str(current))) == os.path.normcase(
        os.path.abspath(str(target))
    )


def needs_handoff(
    executable: str | Path, venv_python: Path | None = None, env: dict[str, str] | None = None
) -> bool:
    """True when app.py must re-execute under the project venv interpreter."""
    venv_python = VENV_PYTHON if venv_python is None else venv_python
    env = os.environ if env is None else env
    if env.get(REEXEC_VAR) == "1":
        return False
    return not same_interpreter(executable, venv_python)


def handoff(argv: list[str], venv_python: Path | None = None, env: dict[str, str] | None = None) -> int:
    """Run app.py under the venv interpreter and return its exit code."""
    venv_python = VENV_PYTHON if venv_python is None else venv_python
    child_env = dict(os.environ if env is None else env)
    child_env[REEXEC_VAR] = "1"
    script = str(PROJECT_ROOT / "app.py")
    return subprocess.call([str(venv_python), script, *argv], env=child_env)


def port_is_free(port: int, host: str = HOST) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind((host, port))
        except OSError:
            return False
    return True


def preflight(port: int, dist_index: Path | None = None) -> tuple[int, str] | None:
    """Return (exit_code, message) for the first failing launch check, else None."""
    dist_index = DIST_INDEX if dist_index is None else dist_index
    if not port_is_free(port):
        return EXIT_SETUP, port_conflict_message(port)
    if not dist_index.is_file():
        return EXIT_SETUP, missing_build_message()
    return None


def health_ok(port: int, timeout: float = 1.0) -> bool:
    try:
        with urllib.request.urlopen(f"http://{HOST}:{port}/api/health", timeout=timeout) as resp:
            return resp.status == 200
    except OSError:
        return False


def open_browser_after_health(
    port: int,
    deadline_s: float = 30.0,
    interval_s: float = 0.2,
    check=health_ok,
    opener=webbrowser.open,
    clock=time.monotonic,
    sleeper=time.sleep,
) -> bool:
    """Poll /api/health; open the browser only once it answers. Returns whether it opened."""
    end = clock() + deadline_s
    while clock() < end:
        if check(port):
            opener(f"http://{HOST}:{port}/")
            return True
        sleeper(interval_s)
    return False


def serve(port: int) -> int:
    sys.path.insert(0, str(PROJECT_ROOT / "backend"))
    import uvicorn

    from ghostshift.api.main import create_app

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    app = create_app()
    server = uvicorn.Server(uvicorn.Config(app, host=HOST, port=port, log_level="info", workers=1))
    threading.Thread(target=open_browser_after_health, args=(port,), daemon=True).start()
    server.run()
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if needs_handoff(sys.executable):
        if not VENV_PYTHON.is_file():
            print(missing_venv_message(), file=sys.stderr)
            return 1
        return handoff(argv)
    port = resolve_port()
    failure = preflight(port)
    if failure is not None:
        code, message = failure
        print(message, file=sys.stderr)
        return code
    return serve(port)


if __name__ == "__main__":
    sys.exit(main())
