"""Launcher unit tests (task 16.2; Requirements 19.5, 19.7, 19.8, 19.9, 19.12, 19.14).

Never starts a real server or opens a real browser. Real launch checks are task 20.4.
"""

from __future__ import annotations

import importlib.util
import socket
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("ghostshift_app", ROOT / "app.py")
app = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(app)


REAL_OPEN_AFTER_HEALTH = app.open_browser_after_health


@pytest.fixture(autouse=True)
def _no_real_server_or_browser(monkeypatch):
    """Any unexpected serve()/browser call fails at once. Tests that need a stub override it."""

    def _fail(name):
        def inner(*args, **kwargs):
            pytest.fail(f"unexpected {name} call")

        return inner

    monkeypatch.setattr(app, "serve", _fail("serve()"))
    monkeypatch.setattr(app, "open_browser_after_health", _fail("open_browser_after_health()"))
    monkeypatch.setattr(app.webbrowser, "open", _fail("webbrowser.open()"))


def _free_port() -> int:
    with socket.socket() as s:
        s.bind((app.HOST, 0))
        return s.getsockname()[1]


@pytest.fixture
def fake_venv(tmp_path, monkeypatch):
    venv = tmp_path / ".venv" / "Scripts" / "python.exe"
    venv.parent.mkdir(parents=True)
    venv.write_text("")
    monkeypatch.setattr(app, "VENV_PYTHON", venv)
    monkeypatch.delenv("GHOSTSHIFT_REEXEC", raising=False)
    monkeypatch.delenv("GHOSTSHIFT_PORT", raising=False)
    return venv


# --- hand-off decision -------------------------------------------------------------


def test_handoff_decision():
    assert app.needs_handoff("C:/other/python.exe", app.VENV_PYTHON, {})
    assert not app.needs_handoff(str(app.VENV_PYTHON), app.VENV_PYTHON, {})
    assert not app.needs_handoff("C:/other/python.exe", app.VENV_PYTHON, {"GHOSTSHIFT_REEXEC": "1"})


def test_loop_guard_only_honours_value_1():
    assert app.needs_handoff("C:/other/python.exe", app.VENV_PYTHON, {"GHOSTSHIFT_REEXEC": "0"})


def test_same_interpreter_is_case_insensitive_on_windows_paths():
    assert app.same_interpreter(str(app.VENV_PYTHON), str(app.VENV_PYTHON).upper()) == (
        sys.platform == "win32"
    )


def test_main_handoff_passes_args_exit_code_and_guard(fake_venv, monkeypatch):
    calls = []

    def fake_call(cmd, env=None):
        calls.append((cmd, env))
        return 7

    monkeypatch.setattr(app.subprocess, "call", fake_call)
    monkeypatch.setattr(sys, "executable", "C:/elsewhere/python.exe")
    assert app.main(["--foo", "bar"]) == 7
    (cmd, env), = calls
    assert cmd[0] == str(fake_venv)
    assert Path(cmd[1]).name == "app.py"
    assert cmd[2:] == ["--foo", "bar"]
    assert env["GHOSTSHIFT_REEXEC"] == "1"


def test_main_no_handoff_when_guard_set(fake_venv, monkeypatch, tmp_path):
    monkeypatch.setattr(app.subprocess, "call", lambda *a, **k: pytest.fail("re-exec"))
    monkeypatch.setattr(sys, "executable", "C:/elsewhere/python.exe")
    monkeypatch.setenv("GHOSTSHIFT_REEXEC", "1")
    monkeypatch.setenv("GHOSTSHIFT_PORT", str(_free_port()))
    monkeypatch.setattr(app, "DIST_INDEX", tmp_path / "index.html")
    # preflight fails (no build) so no server is needed; proves we ran in-process.
    assert app.main([]) == 2


def test_main_no_handoff_when_running_under_venv(fake_venv, monkeypatch):
    monkeypatch.setattr(app.subprocess, "call", lambda *a, **k: pytest.fail("re-exec"))
    monkeypatch.setattr(sys, "executable", str(fake_venv))
    monkeypatch.setenv("GHOSTSHIFT_PORT", "8123")
    served = []
    monkeypatch.setattr(app, "preflight", lambda port: None)
    monkeypatch.setattr(app, "serve", lambda port: served.append(port) or 0)
    assert app.main([]) == 0
    assert served == [8123]


# --- missing venv ------------------------------------------------------------------


def test_missing_venv_message_has_exact_setup_commands():
    msg = app.missing_venv_message()
    for cmd in (
        "python -m venv .venv",
        r".venv\Scripts\python.exe -m pip install --require-hashes -r requirements.lock.txt",
        "cd frontend",
        "npm ci",
        "npm run build",
    ):
        assert cmd in msg


def test_main_missing_venv_exits_nonzero_with_stderr_message(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(app, "VENV_PYTHON", tmp_path / "nope" / "python.exe")
    monkeypatch.delenv("GHOSTSHIFT_REEXEC", raising=False)
    monkeypatch.setattr(sys, "executable", "C:/elsewhere/python.exe")
    monkeypatch.setattr(app.subprocess, "call", lambda *a, **k: pytest.fail("re-exec"))
    assert app.main([]) != 0
    captured = capsys.readouterr()
    assert "npm ci" in captured.err and "python -m venv .venv" in captured.err
    assert captured.out == ""


# --- preflight: port conflict and missing build -----------------------------------


def test_port_conflict_message_names_port():
    assert "8765" in app.port_conflict_message(8765)
    assert "GHOSTSHIFT_PORT" in app.port_conflict_message(8765)


def test_preflight_port_conflict_exit_2_names_port():
    with socket.socket() as s:
        s.bind((app.HOST, 0))
        s.listen()
        port = s.getsockname()[1]
        result = app.preflight(port, Path(__file__))
    assert result is not None and result[0] == 2
    assert str(port) in result[1]


def test_preflight_missing_build_exit_2(tmp_path):
    result = app.preflight(_free_port(), tmp_path / "index.html")
    assert result is not None and result[0] == 2
    assert "npm ci" in result[1] and "npm run build" in result[1]


def test_preflight_ok_when_port_free_and_build_present():
    assert app.preflight(_free_port(), Path(__file__)) is None


def test_main_port_conflict_exit_2_message_on_stderr(fake_venv, monkeypatch, capsys):
    monkeypatch.setattr(sys, "executable", str(fake_venv))
    monkeypatch.setattr(app, "serve", lambda port: pytest.fail("served"))
    with socket.socket() as s:
        s.bind((app.HOST, 0))
        s.listen()
        port = s.getsockname()[1]
        monkeypatch.setenv("GHOSTSHIFT_PORT", str(port))
        assert app.main([]) == 2
    assert str(port) in capsys.readouterr().err


def test_main_missing_build_exit_2_message_on_stderr(fake_venv, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(sys, "executable", str(fake_venv))
    real = app.preflight
    dist = tmp_path / "missing" / "index.html"
    monkeypatch.setattr(app, "preflight", lambda port: real(port, dist))
    monkeypatch.setattr(app, "serve", lambda port: pytest.fail("served"))
    monkeypatch.setenv("GHOSTSHIFT_PORT", str(_free_port()))
    assert app.main([]) == 2
    assert "npm run build" in capsys.readouterr().err


# --- port override -----------------------------------------------------------------


def test_resolve_port_default_and_override():
    assert app.resolve_port({}) == 8765
    assert app.resolve_port({"GHOSTSHIFT_PORT": "  "}) == 8765
    assert app.resolve_port({"GHOSTSHIFT_PORT": "9001"}) == 9001


def test_main_honours_ghostshift_port_override(fake_venv, monkeypatch):
    monkeypatch.setattr(sys, "executable", str(fake_venv))
    port = _free_port()
    monkeypatch.setenv("GHOSTSHIFT_PORT", str(port))
    seen = []
    monkeypatch.setattr(app, "preflight", lambda p: seen.append(("pre", p)))
    monkeypatch.setattr(app, "serve", lambda p: seen.append(("serve", p)) or 0)
    assert app.main([]) == 0
    assert seen == [("pre", port), ("serve", port)]


# --- data path ---------------------------------------------------------------------


def test_data_dir_is_project_data_and_matches_default_db_path():
    sys.path.insert(0, str(ROOT / "backend"))
    from ghostshift.persistence.db import default_db_path

    assert app.DATA_DIR == ROOT / "data"
    assert default_db_path().parent == app.DATA_DIR


# --- browser opens only after health -----------------------------------------------


def test_browser_opens_only_after_health():
    opened = []
    checks = []
    answers = iter([False, False, True])

    def check(port):
        checks.append(len(opened))
        return next(answers)

    ok = REAL_OPEN_AFTER_HEALTH(
        1234, check=check, opener=opened.append, sleeper=lambda s: None
    )
    assert ok and opened == [f"http://{app.HOST}:1234/"]
    assert checks == [0, 0, 0]  # never opened before a passing check


def test_browser_not_opened_when_health_times_out():
    opened = []
    now = [0.0]

    def sleeper(s):
        now[0] += s

    ok = REAL_OPEN_AFTER_HEALTH(
        1234,
        deadline_s=1.0,
        interval_s=0.25,
        check=lambda p: False,
        opener=opened.append,
        clock=lambda: now[0],
        sleeper=sleeper,
    )
    assert ok is False and opened == []
