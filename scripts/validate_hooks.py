"""Validate .kiro/hooks/*.json (v1 schema, DDR-4).

Checks shape, that each matcher matches intended paths (both slash styles) and
no unrelated paths, and that every Python command uses .venv\\Scripts\\python.exe.
Exits non-zero on any problem.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOOKS_DIR = ROOT / ".kiro" / "hooks"
VENV_PY = ".venv\\Scripts\\python.exe"

# file name -> (paths that must match, paths that must not match), in slash style "/".
CASES = {
    "ghostshift-engine-check.json": (
        ["backend/ghostshift/engine/units.py", "backend/ghostshift/engine/sub/x.py"],
        ["backend/ghostshift/forecast/a.py", "backend/ghostshift/engine/data.json",
         "frontend/src/state/s.ts", "backend/tests/engine/test_units_basic.py"],
    ),
    "ghostshift-persistence-check.json": (
        ["backend/ghostshift/persistence/db.sql", "backend/ghostshift/persistence/repo.py",
         "backend/ghostshift/services/s.py"],
        ["backend/ghostshift/engine/units.py", "backend/ghostshift/forecast/m.py",
         "backend/ghostshift/api/__init__.py", "backend/ghostshift/persistence/x.txt"],
    ),
    "ghostshift-forecast-check.json": (
        ["backend/ghostshift/forecast/model.py", "backend/ghostshift/forecast/bounds.py"],
        ["backend/ghostshift/engine/units.py", "backend/ghostshift/services/s.py",
         "frontend/src/state/s.ts"],
    ),
    "ghostshift-frontend-check.json": (
        ["frontend/src/state/s.ts", "frontend/src/components/C.tsx",
         "frontend/src/animation/a.ts"],
        ["frontend/src/main.tsx", "backend/ghostshift/engine/units.py",
         "frontend/src/state/s.css"],
    ),
}


def _both(path: str) -> list[str]:
    return [path, path.replace("/", "\\")]


def validate_hook_file(path: Path, good: list[str], bad: list[str]) -> list[str]:
    errs: list[str] = []
    label = path.name
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return [f"{label}: cannot read JSON: {e}"]
    if not isinstance(data, dict) or data.get("version") != "v1":
        errs.append(f"{label}: version must be 'v1'")
    hooks = data.get("hooks") if isinstance(data, dict) else None
    if not isinstance(hooks, list) or not hooks:
        return errs + [f"{label}: 'hooks' must be a non-empty list"]
    for i, h in enumerate(hooks):
        tag = f"{label}[{i}]"
        if not isinstance(h, dict):
            errs.append(f"{tag}: hook must be an object")
            continue
        for k in ("name", "trigger", "matcher", "action"):
            if k not in h:
                errs.append(f"{tag}: missing '{k}'")
        if errs and any(e.startswith(tag) and "missing" in e for e in errs):
            continue
        if not isinstance(h["name"], str) or not h["name"].strip():
            errs.append(f"{tag}: name must be a non-empty string")
        if h["trigger"] != "PostFileSave":
            errs.append(f"{tag}: trigger must be 'PostFileSave'")
        action = h["action"]
        if not isinstance(action, dict) or action.get("type") != "command" \
                or not isinstance(action.get("command"), str) or not action["command"].strip():
            errs.append(f"{tag}: action must be a command with a non-empty command string")
        else:
            cmd = action["command"]
            if re.search(r"\b(python|pytest)\b", cmd, re.I) and not cmd.startswith(VENV_PY):
                errs.append(f"{tag}: Python command must start with {VENV_PY}: {cmd}")
        try:
            rx = re.compile(h["matcher"])
        except (re.error, TypeError) as e:
            errs.append(f"{tag}: invalid matcher regex: {e}")
            continue
        for p in good:
            for variant in _both(p):
                if not rx.search(variant):
                    errs.append(f"{tag}: matcher should match {variant!r}")
        for p in bad:
            for variant in _both(p):
                if rx.search(variant):
                    errs.append(f"{tag}: matcher should not match {variant!r}")
    return errs


def validate_all(hooks_dir: Path = HOOKS_DIR) -> list[str]:
    errs: list[str] = []
    found = {p.name for p in hooks_dir.glob("*.json")}
    for name in sorted(set(CASES) - found):
        errs.append(f"{name}: missing")
    for name in sorted(found - set(CASES)):
        errs.append(f"{name}: no validation case defined")
    for name in sorted(found & set(CASES)):
        good, bad = CASES[name]
        errs.extend(validate_hook_file(hooks_dir / name, good, bad))
    return errs


def main() -> int:
    errs = validate_all()
    for e in errs:
        print("ERROR:", e)
    print("HOOKS_OK" if not errs else f"HOOKS_FAILED ({len(errs)} problems)")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())
