"""Verify that installed dependencies match the lock files.

Modes:
  --current  Fast. Compare the existing .venv `pip freeze --all` with the pins in
             requirements.lock.txt, and `npm ls --depth=0 --json` with package.json.
             Nothing is installed.
  (default)  Full reproduction. Create a clean temporary venv from the same base
             interpreter, `pip install --require-hashes -r requirements.lock.txt`,
             compare `pip freeze --all` with the lock. Copy frontend (without
             node_modules) to a temp dir, run `npm ci`, compare `npm ls --all --json`
             with package-lock.json.

Exit code 0 when everything matches, 1 on any mismatch or tool failure.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOCK = ROOT / "requirements.lock.txt"
FRONTEND = ROOT / "frontend"
NPM = "npm.cmd" if sys.platform == "win32" else "npm"
PIN_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==([^\s\\;]+)")


def norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def parse_lock(path: Path = LOCK) -> dict[str, str]:
    pins: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        m = PIN_RE.match(line)
        if m:
            pins[norm(m.group(1))] = m.group(2)
    return pins


def parse_freeze(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        m = PIN_RE.match(line.strip())
        if m:
            out[norm(m.group(1))] = m.group(2)
    return out


def diff(expected: dict[str, str], actual: dict[str, str], label: str) -> list[str]:
    problems = []
    for k in sorted(expected):
        if k not in actual:
            problems.append(f"{label}: missing {k}=={expected[k]}")
        elif actual[k] != expected[k]:
            problems.append(f"{label}: {k} expected {expected[k]} found {actual[k]}")
    for k in sorted(actual):
        if k not in expected:
            problems.append(f"{label}: unexpected {k}=={actual[k]}")
    return problems


def run(cmd: list[str], cwd: Path | None = None) -> str:
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0 and not (cmd[:2] == [NPM, "ls"] and r.stdout.strip()):
        raise RuntimeError(f"command failed ({r.returncode}): {' '.join(cmd)}\n{r.stdout}\n{r.stderr}")
    return r.stdout


def venv_python(venv: Path) -> Path:
    return venv / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")


def check_pip(python: Path, label: str) -> list[str]:
    freeze = run([str(python), "-m", "pip", "freeze", "--all"])
    return diff(parse_lock(), parse_freeze(freeze), label)


def tree_flat(deps: dict, out: dict[str, set[str]]) -> None:
    for name, info in (deps or {}).items():
        v = info.get("version")
        if v:
            out.setdefault(name, set()).add(v)
        tree_flat(info.get("dependencies", {}), out)


def check_npm_current() -> list[str]:
    pkg = json.loads((FRONTEND / "package.json").read_text(encoding="utf-8"))
    declared = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
    ls = json.loads(run([NPM, "ls", "--depth=0", "--json"], cwd=FRONTEND))
    installed = {n: i.get("version") for n, i in ls.get("dependencies", {}).items()}
    problems = []
    for n, v in sorted(declared.items()):
        if n not in installed:
            problems.append(f"npm: missing {n}@{v}")
        elif installed[n] != v:
            problems.append(f"npm: {n} declared {v} installed {installed[n]}")
    for n in sorted(set(installed) - set(declared)):
        problems.append(f"npm: unexpected {n}@{installed[n]}")
    return problems


def check_npm_full(tree: Path) -> list[str]:
    lock = json.loads((tree / "package-lock.json").read_text(encoding="utf-8"))
    expected: dict[str, set[str]] = {}
    for path, info in lock.get("packages", {}).items():
        if not path:
            continue
        name = path.split("node_modules/")[-1]
        if info.get("version"):
            expected.setdefault(name, set()).add(info["version"])
    ls = json.loads(run([NPM, "ls", "--all", "--json"], cwd=tree))
    actual: dict[str, set[str]] = {}
    tree_flat(ls.get("dependencies", {}), actual)
    problems = []
    for n in sorted(expected):
        if n not in actual:
            problems.append(f"npm: missing {n} {sorted(expected[n])}")
        elif actual[n] != expected[n]:
            problems.append(f"npm: {n} lock {sorted(expected[n])} installed {sorted(actual[n])}")
    for n in sorted(set(actual) - set(expected)):
        problems.append(f"npm: unexpected {n} {sorted(actual[n])}")
    return problems


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--current", action="store_true", help="fast mode: compare existing environments, no installs")
    args = ap.parse_args()
    problems: list[str] = []
    try:
        if args.current:
            py = venv_python(ROOT / ".venv")
            problems += check_pip(py, "pip(.venv)")
            problems += check_npm_current()
        else:
            with tempfile.TemporaryDirectory(prefix="ghostshift-locks-") as tmp:
                tmp_path = Path(tmp)
                base = Path(getattr(sys, "_base_executable", sys.executable))
                venv = tmp_path / "venv"
                run([str(base), "-m", "venv", str(venv)])
                py = venv_python(venv)
                run([str(py), "-m", "pip", "install", "--require-hashes", "--no-deps",
                     "-r", str(LOCK)])
                problems += check_pip(py, "pip(clean)")
                copy = tmp_path / "frontend"
                shutil.copytree(FRONTEND, copy,
                                ignore=shutil.ignore_patterns("node_modules", "dist", "test-results"))
                run([NPM, "ci"], cwd=copy)
                problems += check_npm_full(copy)
    except Exception as exc:  # tool failure is a failure
        print(f"ERROR: {exc}")
        return 1
    if problems:
        print("MISMATCH")
        for p in problems:
            print("  " + p)
        return 1
    print("OK: environments match lock files" + (" (current mode)" if args.current else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
