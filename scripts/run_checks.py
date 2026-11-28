"""Single test-execution owner (stdlib only).

Usage: .venv\\Scripts\\python.exe scripts\\run_checks.py <label> [pytest args...]

Writes docs/checks/<label>.txt and appends one line to docs/checks/ledger.txt.

Exit codes:
  pytest's own code (0-5, or any other value the child returned), passed through
  unchanged whenever pytest was started and ran to completion;
  90  usage error (runner);
  91  another run_checks holds the lock (runner; the running log is not touched);
  92  runner error, pytest did not run to completion (runner).
The log's RESULT line names the side that produced the code:
  RESULT=PYTEST code=<n>
  RESULT=RUNNER_FAILURE code=92 reason=<...>
The last line is always "DONE EXIT=<n>" once the runner has finished. A log
without it belongs to a runner that is still running (docs/checks/.lock exists and
its pid is alive) or that was killed (lock exists, pid dead).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import ntpath
import os
import re
import shlex
import subprocess
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHECKS = ROOT / "docs" / "checks"
LOCK = CHECKS / ".lock"
SKIP_DIRS = {"__pycache__", ".hypothesis", ".pytest_cache"}
TREES = ("backend/ghostshift", "backend/tests", "scripts")
SINGLES = ("pyproject.toml", "requirements.lock.txt")
WAIT_LIMIT, POLL = 600, 2
USAGE_ERROR, LOCK_HELD, RUNNER_ERROR = 90, 91, 92
PS_QUERY = (
    "Get-CimInstance Win32_Process | ForEach-Object "
    "{ \"$($_.ProcessId)`t$($_.ParentProcessId)`t$($_.CommandLine)\" }"
)
PYTEST_MODULES = {"pytest", "py.test"}
PYTEST_EXES = {"pytest", "pytest.exe", "py.test", "py.test.exe"}
PYTEST_SCRIPTS = {"pytest", "pytest-script.py", "py.test"}
VALUE_FLAGS = {"-X", "-W", "-Q"}  # interpreter flags that take a separate value


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def revision() -> tuple[str, int]:
    files: dict[str, Path] = {}
    for tree in TREES:
        for p in (ROOT / tree).rglob("*"):
            if p.is_file() and p.suffix != ".pyc" and not SKIP_DIRS & set(p.parts):
                files[p.relative_to(ROOT).as_posix()] = p
    for name in SINGLES:
        if (ROOT / name).is_file():
            files[name] = ROOT / name
    h = hashlib.sha256()
    for rel in sorted(files):
        h.update(rel.encode() + b"\0" + files[rel].read_bytes())
    return h.hexdigest()[:16], len(files)


def pid_alive(pid: int) -> bool:
    if pid == os.getpid():
        return True
    if os.name == "nt":
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                             capture_output=True, text=True).stdout
        return str(pid) in out.split()
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def acquire(label: str) -> str | None:
    """Return None on success, else a message describing the live holder."""
    for _ in range(2):
        try:
            fd = os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                pid = int(LOCK.read_text().split()[0])
            except (OSError, ValueError, IndexError):
                pid = 0
            if pid and pid_alive(pid):
                return f"LOCK_HELD pid={pid} ({LOCK.read_text().strip()})"
            LOCK.unlink(missing_ok=True)  # stale: holder is dead
            continue
        with os.fdopen(fd, "w") as f:
            f.write(f"{os.getpid()} {label}\n")
        return None
    return "LOCK_UNAVAILABLE"


def process_table() -> dict[int, tuple[int, str]]:
    """pid -> (parent pid, command line) for every process (Windows only)."""
    if os.name != "nt":
        return {}
    r = subprocess.run(["powershell.exe", "-NoProfile", "-Command", PS_QUERY],
                       capture_output=True, text=True, errors="replace")
    table: dict[int, tuple[int, str]] = {}
    for line in r.stdout.splitlines():
        parts = line.split("\t", 2)
        if len(parts) == 3 and parts[0].isdigit() and parts[1].isdigit():
            table[int(parts[0])] = (int(parts[1]), parts[2].strip())
    return table


def tokens(cmdline: str) -> list[str]:
    try:
        raw = shlex.split(cmdline, posix=False)
    except ValueError:
        raw = cmdline.split()
    return [t.strip('"') for t in raw]


def is_pytest(cmdline: str) -> bool:
    """True only when the process itself runs pytest.

    Recognised: a pytest launcher executable, ``python [interpreter flags] -m pytest``,
    or ``python [flags] <pytest script>``. Everything after the module name or script
    (labels, paths, pytest's own ``-m`` marker option) is never inspected, so a label
    or argument that merely contains the word "pytest" does not count.
    """
    t = tokens(cmdline)
    if not t:
        return False
    first = ntpath.basename(t[0]).lower()
    if first in PYTEST_EXES:
        return True
    if not (first.startswith("python") or first in {"py", "py.exe"}):
        return False
    i = 1
    while i < len(t):
        tok = t[i]
        if tok == "-m":
            return i + 1 < len(t) and t[i + 1] in PYTEST_MODULES
        if tok.startswith("-m") and len(tok) > 2:
            return tok[2:] in PYTEST_MODULES
        if tok in VALUE_FLAGS:
            i += 2
            continue
        if tok.startswith("-"):
            i += 1
            continue
        return ntpath.basename(tok).lower() in PYTEST_SCRIPTS
    return False


def own_ancestry(table: dict[int, tuple[int, str]]) -> set[int]:
    """This process plus its ancestors (venv launcher, cmd.exe, ...)."""
    seen: set[int] = set()
    pid = os.getpid()
    while pid and pid not in seen:
        seen.add(pid)
        pid = table.get(pid, (0, ""))[0]
    return seen


def descends_from_self(pid: int, table: dict[int, tuple[int, str]]) -> bool:
    """True for this process's own children (our pytest child and its launcher)."""
    me, guard = os.getpid(), set()
    pid = table.get(pid, (0, ""))[0]
    while pid and pid not in guard:
        if pid == me:
            return True
        guard.add(pid)
        pid = table.get(pid, (0, ""))[0]
    return False


def other_pytests() -> list[tuple[int, str]]:
    """Real pytest processes that are neither this runner's ancestors nor children."""
    table = process_table()
    mine = own_ancestry(table)
    return [
        (pid, cmd)
        for pid, (_ppid, cmd) in sorted(table.items())
        if pid not in mine and not descends_from_self(pid, table) and is_pytest(cmd)
    ]


def fmt(procs: list[tuple[int, str]]) -> str:
    return "; ".join(f"{p}: {c}" for p, c in procs)


def main() -> int:
    if len(sys.argv) < 2 or not re.fullmatch(r"[a-z0-9-]+", sys.argv[1]):
        print("usage: run_checks.py <label matching [a-z0-9-]+> [pytest args...]")
        return USAGE_ERROR
    label, args = sys.argv[1], sys.argv[2:]
    CHECKS.mkdir(parents=True, exist_ok=True)
    log_path = CHECKS / f"{label}.txt"
    held = acquire(label)
    if held:
        refused = CHECKS / f"{label}.refused.txt"
        refused.write_text(
            f"LABEL={label}\n{held}\nRESULT=RUNNER_FAILURE code={LOCK_HELD} reason=lock held\n"
            f"DONE EXIT={LOCK_HELD}\n", encoding="utf-8")
        print(held)
        return LOCK_HELD
    rev, child_code, reason, last = "unknown", None, "", ""
    try:
        with open(log_path, "w", encoding="utf-8", newline="\n") as log:
            def w(s: str) -> None:
                log.write(s + "\n")
                log.flush()
            proc = None
            try:
                rev, nfiles = revision()
                cmd = [sys.executable, "-u", "-m", "pytest", *args, "-p", "no:cacheprovider"]
                w(f"LABEL={label}")
                w(f"REVISION={rev}")
                w(f"FILES={nfiles}")
                w(f"STARTED={now()}")
                w(f"PYTHON={sys.version}")
                w(f"CMD={cmd}")
                t0, waited_for = time.time(), []
                while True:
                    procs = other_pytests()
                    for p in procs:
                        if p not in waited_for:
                            waited_for.append(p)
                    if not procs:
                        break
                    if time.time() - t0 >= WAIT_LIMIT:
                        w("OVERLAP_UNRESOLVED")
                        break
                    time.sleep(POLL)
                w(f"WAITED_FOR={fmt(waited_for) or 'none'}")
                w(f"WAIT_SECONDS={int(time.time() - t0)}")
                w("CHILD_STARTED=yes")
                proc = subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.PIPE,
                                        stderr=subprocess.STDOUT, text=True,
                                        encoding="utf-8", errors="replace")
                for line in proc.stdout:
                    line = line.rstrip("\n")
                    if re.search(r"\d+ (passed|failed)", line):
                        last = line
                    w(line)
                child_code = proc.wait()
                w(f"CHILD_EXIT={child_code}")
            except BaseException as exc:  # noqa: BLE001 - recorded as a runner failure
                reason = f"{type(exc).__name__}: {exc}"
                w("RUNNER_EXCEPTION")
                for tb_line in traceback.format_exc().splitlines():
                    w(tb_line)
                if proc is not None and proc.poll() is None:
                    proc.kill()
                    proc.wait()
                    w("CHILD_KILLED=yes (pytest did not finish)")
                child_code = None
            try:
                during = other_pytests()
                w(f"OVERLAP_AT_END={fmt(during) or 'none'}")
                rev_after, _ = revision()
                w(f"REVISION_AFTER={rev_after}")
                w(f"REVISION_CHANGED={'no' if rev_after == rev else 'yes'}")
            except Exception as exc:  # noqa: BLE001 - never mask the child's code
                w(f"POST_CHECK_ERROR={type(exc).__name__}: {exc}")
            if child_code is not None:
                code = child_code
                w(f"RESULT=PYTEST code={code}")
            else:
                code = RUNNER_ERROR
                w(f"RESULT=RUNNER_FAILURE code={code} reason={reason}")
            w(f"FINISHED={now()}")
            w(f"DONE EXIT={code}")
        kind = "pytest" if child_code is not None else "runner-failure"
        with open(CHECKS / "ledger.txt", "a", encoding="utf-8") as led:
            led.write(f"{now()} {label} rev={rev} {kind} exit={code} {last.strip()}\n")
        return code
    finally:
        LOCK.unlink(missing_ok=True)


if __name__ == "__main__":
    sys.exit(main())
