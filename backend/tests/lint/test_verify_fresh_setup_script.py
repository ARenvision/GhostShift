"""Static checks for scripts/verify_fresh_setup.ps1 (task 20.4; Requirements 20.16, 19.5, 19.9, 19.15).

The runtime check (clean project copy, two launches) is recorded in docs/checks/verify-fresh-setup.txt.
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts" / "verify_fresh_setup.ps1"
_spec = importlib.util.spec_from_file_location("ghostshift_app_setup_lint", ROOT / "app.py")
app = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(app)


def _text() -> str:
    return SCRIPT.read_text(encoding="ascii")


def test_script_exists_and_is_ascii() -> None:
    assert SCRIPT.is_file()
    SCRIPT.read_bytes().decode("ascii")


def test_contains_every_launcher_setup_command() -> None:
    text = _text()
    for command in app.SETUP_COMMANDS:
        assert command in text, command
    assert "python app.py" in text


def test_checks_health_history_and_persistence() -> None:
    text = _text()
    assert "/api/health" in text
    assert "/api/history?window=5" in text
    assert "history is empty on launch 1" in text
    assert "history changed across restart" in text


def test_shutdown_is_checked_and_scoped_to_started_tree() -> None:
    text = _text()
    assert "taskkill /PID " in text and " /T /F" in text
    assert "$tk = $LASTEXITCODE" in text
    assert "WaitForExit($StopTimeoutSeconds * 1000)" in text
    assert "Wait-PortFree" in text
    assert "CLEANUP_ERRORS" in text
    # PASS is reported only when no cleanup error was recorded.
    assert re.search(r"\(\$result -eq 'PASS'\) -and \(\$script:cleanupErrors\.Count -eq 0\)", text)
    assert "Get-Process" not in text and "Stop-Process" not in text


def test_dev_workspace_guard_and_honest_browser_status() -> None:
    text = _text()
    assert "refused-dev-workspace" in text
    assert re.search(r"\$root -ieq \$DevWorkspace\) -and -not \$AllowDevWorkspace", text)
    assert "BROWSER_OPEN=pending-manual-confirmation" in text
    assert "assumed-after-health" not in text
    for match in re.finditer(r"Start-Sleep\s+-Seconds\s+(\d+)", text):
        assert int(match.group(1)) <= 1
