import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("validate_hooks", ROOT / "scripts" / "validate_hooks.py")
vh = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(vh)


def test_real_hooks_are_valid():
    assert vh.validate_all() == []
    assert vh.main() == 0


def test_bad_hook_is_reported(tmp_path):
    bad = {"version": "v1", "hooks": [{
        "name": "x", "trigger": "PostFileSave",
        "matcher": ".*",
        "action": {"type": "command", "command": "python -m pytest"},
    }]}
    f = tmp_path / "ghostshift-engine-check.json"
    f.write_text(json.dumps(bad), encoding="utf-8")
    good, unrelated = vh.CASES[f.name]
    errs = vh.validate_hook_file(f, good, unrelated)
    assert any("Python command" in e for e in errs)
    assert any("should not match" in e for e in errs)
