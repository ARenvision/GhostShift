"""GhostShift compatibility check (DDR-1 steps 1-10).

Run with the project interpreter:
    .venv\\Scripts\\python.exe scripts\\check_compat.py [--skip-frontend]

Each step runs in its own subprocess; the return code of every step is captured
separately. The result is written to docs/compatibility-report.md.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"
REPORT = ROOT / "docs" / "compatibility-report.md"
VENV_PY = ROOT / ".venv" / "Scripts" / "python.exe"
PY = str(VENV_PY if VENV_PY.exists() else sys.executable)
EXCERPT = 4000

WARN_RE = re.compile(r"(warning|deprecat|ERR!|WARN|error)", re.I)

PACKAGES = ["numpy", "scipy", "scikit-learn", "fastapi", "uvicorn", "pydantic",
            "pytest", "hypothesis", "httpx", "pip-tools", "pip-licenses"]

IMPORT_CODE = (
    "import sys, importlib\n"
    "print('python', sys.version.replace(chr(10), ' '))\n"
    "print('executable', sys.executable)\n"
    "for m in ['numpy','scipy','sklearn','fastapi','uvicorn','pydantic','pytest','hypothesis','httpx']:\n"
    "    mod = importlib.import_module(m)\n"
    "    print('IMPORTED', m, mod.__version__)\n"
    "from sklearn.neural_network import MLPRegressor\n"
    "print('IMPORT_CHECK_PASS')\n"
)

ML_CODE = textwrap.dedent("""
    import numpy as np
    from numpy.random import Generator, PCG64, SeedSequence
    from sklearn.neural_network import MLPRegressor
    def stream(i):
        return Generator(PCG64(SeedSequence(1).spawn(4)[i]))
    a = stream(0).integers(0, 200, 5).tolist()
    b = stream(0).integers(0, 200, 5).tolist()
    print('RNG_STREAM0', a)
    print('RNG_STREAM1', stream(1).integers(0, 10, 5).tolist())
    print('RNG_REPEAT_MATCH', a == b)
    X = np.array([[1., 2., 3.], [2., 1., 4.], [3., 5., 1.], [4., 3., 2.]])
    Y = np.array([[1., 2., 3., 4., 5.], [2., 3., 4., 5., 6.], [3., 5., 4., 7., 6.], [4., 4., 6., 5., 9.]])
    def fit():
        m = MLPRegressor(hidden_layer_sizes=(4,), activation="tanh", solver="lbfgs",
                         alpha=1.0, max_iter=2000, early_stopping=False, random_state=20240601)
        m.fit(X, Y)
        return m
    m1, m2 = fit(), fit()
    p1, p2 = m1.predict(X[:1]), m2.predict(X[:1])
    print('MLP_FIT_OK iterations', m1.n_iter_, 'outputs', p1.shape[1])
    print('MLP_DETERMINISTIC', bool(np.array_equal(p1, p2)))
    print('SMOKE_ML_PASS')
""")

UVICORN_CODE = textwrap.dedent("""
    import socket, threading, time
    import httpx, uvicorn
    from fastapi import FastAPI
    app = FastAPI()
    @app.get('/health')
    def health():
        return {'ok': True}
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=port, log_level='warning'))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.1)
    print('UVICORN_PORT', port)
    print('UVICORN_STARTED', server.started)
    r = httpx.get(f'http://127.0.0.1:{port}/health', timeout=5)
    print('UVICORN_HTTP', r.status_code, r.json())
    server.should_exit = True
    t.join(timeout=10)
    print('UVICORN_STOPPED', not t.is_alive())
    assert server.started and not t.is_alive()
    print('SMOKE_UVICORN_PASS')
""")

HYPOTHESIS_TEST = textwrap.dedent("""
    from hypothesis import given, strategies as st

    @given(st.lists(st.integers()))
    def test_reverse_twice(xs):
        assert list(reversed(list(reversed(xs)))) == xs
""")


@dataclass
class Step:
    sid: str
    title: str
    command: str = ""
    exit_code: int | None = None
    packages: str = ""
    output: str = ""
    result: str = "NOT RUN"
    notes: list[str] = field(default_factory=list)


def run(cmd: list[str], cwd: Path = ROOT, timeout: int = 600) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout)
        return p.returncode, (p.stdout or "") + (("\n[stderr]\n" + p.stderr) if p.stderr else "")
    except subprocess.TimeoutExpired as e:
        return 124, f"TIMEOUT after {timeout}s\n{e.stdout or ''}\n{e.stderr or ''}"
    except OSError as e:
        return 127, f"OSError: {e}"


def fmt(cmd: list[str]) -> str:
    return " ".join(f'"{c}"' if " " in c else c for c in cmd)


def excerpt(text: str) -> str:
    text = text.strip()
    if len(text) <= EXCERPT:
        return text
    return text[:EXCERPT // 2] + "\n... [truncated] ...\n" + text[-EXCERPT // 2:]


def exec_step(step: Step, cmd: list[str], cwd: Path = ROOT, timeout: int = 600,
              pass_marker: str | None = None) -> None:
    step.command = fmt(cmd) + ("" if cwd == ROOT else f"   (cwd: {cwd})")
    step.exit_code, step.output = run(cmd, cwd, timeout)
    ok = step.exit_code == 0 and (pass_marker is None or pass_marker in step.output)
    step.result = "PASS" if ok else "FAIL"
    if ok and WARN_RE.search(step.output):
        step.result = "PASS (with warnings)"


def py_code_step(step: Step, code: str, marker: str) -> None:
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "step.py"
        f.write_text(code, encoding="utf-8")
        exec_step(step, [PY, str(f)], pass_marker=marker)
    step.command = f"{PY} <temp script: {step.sid}>  (script body listed in scripts/check_compat.py)"


def pip_versions() -> str:
    code, out = run([PY, "-m", "pip", "list", "--format=freeze"], timeout=120)
    if code != 0:
        return f"pip list failed (exit {code})"
    want = {p.lower() for p in PACKAGES}
    rows = [l for l in out.splitlines() if l.split("==")[0].lower() in want]
    return "; ".join(rows)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-frontend", action="store_true")
    args = ap.parse_args()

    steps: list[Step] = []
    started = _dt.datetime.now().isoformat(timespec="seconds")

    # 1: versions
    s = Step("1", "Interpreter, Node and npm versions")
    npm = shutil.which("npm.cmd") or shutil.which("npm")
    node = shutil.which("node")
    s.command = f"{PY} --version; {node} --version; {npm} --version"
    outs, codes = [], []
    for c in ([PY, "--version"], [node or "node", "--version"], [npm or "npm", "--version"]):
        rc, o = run(c, timeout=60)
        codes.append(rc)
        outs.append(f"{fmt(c)} -> exit {rc}: {o.strip()}")
    s.exit_code = max(codes)
    s.output = "\n".join(outs) + f"\nplatform: {platform.platform()} {platform.machine()}"
    s.packages = "Python (project .venv), Node, npm"
    s.result = "PASS" if s.exit_code == 0 else "FAIL"
    s.notes.append("Node 25 is an odd-numbered, non-LTS line (information only, not a failure).")
    steps.append(s)

    # 2: venv interpreter exists
    s = Step("2", "Project interpreter exists")
    s.command = f"check {VENV_PY}"
    s.exit_code = 0 if VENV_PY.exists() else 1
    s.output = f"exists={VENV_PY.exists()}; running interpreter: {sys.executable}"
    s.packages = "venv"
    s.result = "PASS" if s.exit_code == 0 else "FAIL"
    steps.append(s)

    # 3-5: package installation versions (installed earlier by the owner; not re-run here)
    s = Step("3-5", "pip and package installation (recorded, not re-run)")
    s.command = f"{PY} -m pip list --format=freeze"
    s.exit_code, _ = run([PY, "-m", "pip", "--version"], timeout=120)
    s.packages = pip_versions()
    s.output = ("Installation was performed earlier (task 1.1) by the owner through an external "
                "PowerShell session. This script records installed versions only.")
    s.result = "PASS" if s.exit_code == 0 else "FAIL"
    steps.append(s)

    # 6: import check
    s = Step("6", "Import check")
    py_code_step(s, IMPORT_CODE, "IMPORT_CHECK_PASS")
    s.packages = "numpy, scipy, scikit-learn, fastapi, uvicorn, pydantic, pytest, hypothesis, httpx (versions in output)"
    steps.append(s)

    # 7a: ML + RNG smoke
    s = Step("7a", "ML and RNG smoke (Requirement 13.2 MLP parameters, SeedSequence(1).spawn(4) PCG64)")
    py_code_step(s, ML_CODE, "SMOKE_ML_PASS")
    s.packages = "numpy, scikit-learn"
    s.notes.append("A sklearn ConvergenceWarning on the 4-sample smoke set is informational; the design requires it to be surfaced, not suppressed (Requirement 13.9).")
    steps.append(s)

    # 7b: uvicorn
    s = Step("7b", "uvicorn start/stop on a free port")
    py_code_step(s, UVICORN_CODE, "SMOKE_UVICORN_PASS")
    s.packages = "fastapi, uvicorn, httpx"
    steps.append(s)

    # 7c / 8: hypothesis and pytest
    s = Step("7c-8", "pytest --version and one Hypothesis test")
    with tempfile.TemporaryDirectory() as td:
        (Path(td) / "test_hyp.py").write_text(HYPOTHESIS_TEST, encoding="utf-8")
        rc1, o1 = run([PY, "-m", "pytest", "--version"], timeout=120)
        cmd = [PY, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(Path(td) / "test_hyp.py")]
        rc2, o2 = run(cmd, timeout=300)
    s.command = f"{PY} -m pytest --version; {fmt(cmd[:-1])} <temp test_hyp.py>"
    s.exit_code = rc1 or rc2
    s.output = f"[pytest --version] exit {rc1}\n{o1.strip()}\n[hypothesis test] exit {rc2}\n{o2.strip()}"
    s.packages = "pytest, hypothesis"
    s.result = "PASS" if s.exit_code == 0 else "FAIL"
    steps.append(s)

    if not args.skip_frontend:
        s = Step("9a", "npm ls --depth=0 (frontend)")
        exec_step(s, [npm, "ls", "--depth=0"], FRONTEND, 300)
        s.packages = "see output"
        steps.append(s)

        s = Step("10a", "npm run build")
        exec_step(s, [npm, "run", "build"], FRONTEND, 900)
        s.packages = "typescript, vite"
        steps.append(s)

        s = Step("10b", "npm test -- --run")
        exec_step(s, [npm, "test", "--", "--run"], FRONTEND, 900)
        s.packages = "vitest, jsdom, fast-check"
        if "reading 'config'" in s.output:
            s.notes.append("The earlier intermittent vitest suite failure (Cannot read properties of undefined (reading 'config')) RECURRED in this run.")
        else:
            s.notes.append("The earlier intermittent vitest 'reading config' failure did not recur in this run.")
        steps.append(s)

        s = Step("10c", "Playwright smoke test (npm run test:e2e)")
        exec_step(s, [npm, "run", "test:e2e"], FRONTEND, 900)
        s.packages = "@playwright/test, chromium"
        steps.append(s)
    else:
        steps.append(Step("9-10", "Frontend steps", result="SKIPPED (--skip-frontend)"))

    write_report(steps, started)
    failed = [x for x in steps if x.result.startswith("FAIL")]
    print(f"REPORT {REPORT}")
    print("COMPAT_FAILURES", [x.sid for x in failed])
    print("CHECK_COMPAT_DONE")
    return 1 if failed else 0


def write_report(steps: list[Step], started: str) -> None:
    lines = [
        "# GhostShift Compatibility Report",
        "",
        f"Generated by `scripts/check_compat.py` at {started} on {platform.platform()}.",
        "",
        "## Overall",
        "",
        "| Step | Title | Exit code | Result |",
        "| --- | --- | --- | --- |",
    ]
    for s in steps:
        lines.append(f"| {s.sid} | {s.title} | {s.exit_code if s.exit_code is not None else '-'} | {s.result} |")
    lines.append("")
    for s in steps:
        lines += [
            f"## Step {s.sid}: {s.title}",
            "",
            f"- Command: `{s.command}`" if s.command else "- Command: (not run)",
            f"- Exit code: {s.exit_code if s.exit_code is not None else '-'}",
            f"- Package and version: {s.packages or '-'}",
        ]
        for n in s.notes:
            lines.append(f"- Note: {n}")
        warn = [l.strip() for l in s.output.splitlines() if WARN_RE.search(l)]
        lines.append("- Error / warning text: " + ("see below" if warn else "none"))
        for w in dict.fromkeys(warn):
            lines.append(f"  - `{w[:300]}`")
        lines += ["", "Output excerpt:", "", "```text", excerpt(s.output), "```", "",
                  f"**Result: {s.result}**", ""]
    REPORT.write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
