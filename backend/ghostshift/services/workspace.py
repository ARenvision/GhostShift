"""Workspace archive, fresh start, and restore (DDR-18, Requirement 31).

The workspace is the application database file; archives are SQLite copies in "archives" beside it.

Coordination. ``WorkspaceGate`` is shared by the whole app: every mutating HTTP request (plans, run
lifecycle, playback speed, replay) holds a mutation slot for its whole duration (see
``ghostshift.api.workspace_middleware``). A switch takes the gate exclusively: new mutations are
refused at once with WORKSPACE_SWITCHING, and the switch waits a bounded time for in-flight ones to
finish. The gate is held through archive, preparation, replacement, and recovery, so no application
write can land between the archive and the replacement. The run clock writes only while a Run is
running; a switch refuses running and paused Runs, and starting or resuming one is a gated mutation.

Copies. Every copy uses ``sqlite3.Connection.backup`` from a connection with no open transaction,
in steps, with a progress callback that aborts at a deadline, so a lock held elsewhere (for example
another process) cannot stall a switch. The archive is verified (integrity, schema version, and the
row count of every table) before anything changes, and a verified archive is never deleted.

Recovery. If the replacement fails, the workspace is checked against the archived snapshot. It is
copied back from the archive only when it no longer matches; nothing newer can exist because the
gate was held throughout.
"""

from __future__ import annotations

import re
import shutil
import sqlite3
import tempfile
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator

from ghostshift.persistence.db import connect
from ghostshift.persistence.migrate import current_version
from ghostshift.services import playback

ARCHIVE_DIR_NAME = "archives"
ARCHIVE_ID = re.compile(r"^workspace-\d{8}T\d{12}Z(-\d+)?$")
BACKUP_DEADLINE_SECONDS = 30.0
DRAIN_TIMEOUT_SECONDS = 10.0
BUSY_MESSAGE = (
    "A run is running or paused. Finish it or cancel it on the Live Floor before starting fresh or restoring."
)
SWITCHING_MESSAGE = "The workspace is being archived or restored. Try again in a moment."


class WorkspaceError(Exception):
    def __init__(self, code: str, message: str, step: str | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.step = step


class WorkspaceGate:
    """Shared between mutating requests (counted slots) and a workspace switch (exclusive)."""

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._active = 0
        self._switching = False

    @property
    def switching(self) -> bool:
        return self._switching

    def enter_mutation(self) -> None:
        with self._cond:
            if self._switching:
                raise WorkspaceError("WORKSPACE_SWITCHING", SWITCHING_MESSAGE, "gate")
            self._active += 1

    def exit_mutation(self) -> None:
        with self._cond:
            self._active -= 1
            self._cond.notify_all()

    @contextmanager
    def mutation(self) -> Iterator[None]:
        self.enter_mutation()
        try:
            yield
        finally:
            self.exit_mutation()

    @contextmanager
    def exclusive(self, timeout: float = DRAIN_TIMEOUT_SECONDS) -> Iterator[None]:
        with self._cond:
            if self._switching:
                raise WorkspaceError("WORKSPACE_SWITCHING", SWITCHING_MESSAGE, "gate")
            self._switching = True  # new mutations are refused from here on
            drained = self._cond.wait_for(lambda: self._active == 0, timeout)
            if not drained:
                self._switching = False
                self._cond.notify_all()
                raise WorkspaceError(
                    "WORKSPACE_BUSY",
                    "Another change is still being saved. Nothing was changed; try again in a moment.",
                    "gate",
                )
        try:
            yield
        finally:
            with self._cond:
                self._switching = False
                self._cond.notify_all()


# ---- Inspection ----------------------------------------------------------------------------


def archive_dir(db_path: Path) -> Path:
    return Path(db_path).parent / ARCHIVE_DIR_NAME


def table_counts(conn: sqlite3.Connection) -> dict[str, int]:
    names = [
        r[0]
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )
    ]
    return {n: int(conn.execute(f'SELECT COUNT(*) FROM "{n}"').fetchone()[0]) for n in names}


def active_run(conn: sqlite3.Connection) -> dict[str, str] | None:
    row = conn.execute("SELECT id, state FROM run WHERE state IN ('running', 'paused') LIMIT 1").fetchone()
    return None if row is None else {"run_id": row[0], "state": row[1]}


def summary(conn: sqlite3.Connection) -> dict[str, int]:
    def one(sql: str) -> int:
        return int(conn.execute(sql).fetchone()[0])

    return {
        "plans": one("SELECT COUNT(*) FROM plan"),
        "runs": one("SELECT COUNT(*) FROM run"),
        "completed_runs": one("SELECT COUNT(*) FROM run WHERE state = 'completed'"),
        "planned_runs": one("SELECT COUNT(*) FROM run WHERE state = 'planned'"),
    }


def _open_ro(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)


def _sound(conn: sqlite3.Connection) -> bool:
    return conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


# ---- Bounded copy --------------------------------------------------------------------------


def backup_copy(source: sqlite3.Connection, target: sqlite3.Connection, deadline: float) -> None:
    """Copy ``source`` into ``target`` in steps; abort with TimeoutError after ``deadline`` seconds.

    Neither connection may hold an open transaction (the backup takes its own locks). The progress
    callback runs after every step, including a step that found the database busy, so a lock held
    elsewhere cannot make the copy wait forever.
    """
    if source.in_transaction or target.in_transaction:
        raise RuntimeError("backup_copy needs connections without an open transaction")
    end = time.monotonic() + deadline

    def progress(_status: int, _remaining: int, _total: int) -> None:
        if time.monotonic() > end:
            raise TimeoutError(f"the copy did not finish within {deadline:g} seconds")

    source.backup(target, pages=256, progress=progress, sleep=0.05)


def verify_copy(path: Path, counts: dict[str, int], version: int) -> None:
    """The copy is sound: integrity ok, the same schema version, the same row count in every table."""
    conn = _open_ro(path)
    try:
        if not _sound(conn):
            raise ValueError("the integrity check failed")
        if current_version(conn) != version:
            raise ValueError(f"schema version {current_version(conn)} is not {version}")
        copied = table_counts(conn)
        if copied != counts:
            diff = sorted(k for k in set(copied) | set(counts) if copied.get(k) != counts.get(k))
            raise ValueError("row counts differ in " + ", ".join(diff))
    finally:
        conn.close()


def _discard(path: Path) -> None:
    """Remove an unverified copy and its sidecar files; a file that cannot be removed is left alone."""
    for p in (path, path.with_name(path.name + "-wal"), path.with_name(path.name + "-shm")):
        try:
            p.unlink(missing_ok=True)
        except OSError:
            pass


def _verified_in_place(path: Path, counts: dict[str, int], version: int) -> bool:
    """True when ``path`` is a complete, verified copy (so a verified archive is never deleted)."""
    try:
        verify_copy(path, counts, version)
        return True
    except Exception:  # noqa: BLE001
        return False


def _new_archive_path(db_path: Path) -> Path:
    d = archive_dir(db_path)
    d.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).isoformat(timespec="microseconds").split("+")[0]
    base = "workspace-" + stamp.replace("-", "").replace(":", "").replace(".", "") + "Z"
    path, n = d / (base + ".sqlite3"), 1
    while path.exists():
        path, n = d / (f"{base}-{n}.sqlite3"), n + 1
    return path


def archive_workspace(db_path: Path, deadline: float = BACKUP_DEADLINE_SECONDS) -> tuple[Path, dict[str, int], int]:
    """Copy and verify the workspace. Call with the gate held exclusively. Returns (path, counts, version)."""
    live = connect(db_path)
    try:
        if active_run(live) is not None:
            raise WorkspaceError("WORKSPACE_BUSY", BUSY_MESSAGE, "check")
        counts = table_counts(live)
        version = current_version(live)
        target = _new_archive_path(db_path)
        # The copy is built under a name that archive listings never open (they match
        # "workspace-*.sqlite3"), and takes its final name only once verified. Otherwise a status
        # poll could open the half-made file and keep it locked (WAL shared memory on Windows).
        partial = target.with_name(target.name + ".partial")
        try:
            dest = sqlite3.connect(str(partial), isolation_level=None)
            try:
                backup_copy(live, dest, deadline)
                dest.execute("PRAGMA journal_mode = DELETE")  # a self-contained single file
            finally:
                dest.close()
            verify_copy(partial, counts, version)
            partial.replace(target)
        except Exception as exc:
            _discard(partial)  # an unverified copy is never kept
            if target.exists() and not _verified_in_place(target, counts, version):
                _discard(target)
            raise WorkspaceError(
                "WORKSPACE_ARCHIVE_FAILED",
                f"The current workspace could not be archived ({exc}). Nothing was changed. "
                "Check free disk space and that no other program has the database open, then try again.",
                "archive",
            ) from exc
    finally:
        live.close()
    return target, counts, version


# ---- Preparation, replacement, recovery ------------------------------------------------------


def prepare_fresh(work: Path, version: int) -> Path:
    """An empty workspace made by the normal migrations, checked in a temporary file."""
    path = work / "fresh.sqlite3"
    conn = connect(path)
    try:
        if not _sound(conn) or current_version(conn) != version:
            raise WorkspaceError("WORKSPACE_INIT_FAILED", "The empty workspace could not be created.", "init")
        if any(n for t, n in table_counts(conn).items() if t != "schema_migration"):
            raise WorkspaceError("WORKSPACE_INIT_FAILED", "The new workspace is not empty.", "init")
    finally:
        conn.close()
    return path


def prepare_restore(work: Path, archive: Path, version: int) -> Path:
    """A copy of the archive, migrated to the current schema and checked, in a temporary file."""
    path = work / "restore.sqlite3"
    shutil.copyfile(archive, path)
    conn = connect(path)
    try:
        if not _sound(conn) or current_version(conn) != version:
            raise WorkspaceError("WORKSPACE_INIT_FAILED", "The archive is damaged or from another version.", "init")
        if active_run(conn) is not None:
            raise WorkspaceError("WORKSPACE_INIT_FAILED", "The archive holds a running or paused run.", "init")
    finally:
        conn.close()
    return path


def replace_workspace(db_path: Path, source: Path, deadline: float) -> dict[str, int]:
    """Copy ``source`` over the workspace and confirm the result. Returns the workspace row counts."""
    src = connect(source)
    try:
        expected = table_counts(src)
        live = connect(db_path)
        try:
            backup_copy(src, live, deadline)
            if not _sound(live) or table_counts(live) != expected:
                raise RuntimeError("the replaced workspace does not match its source")
            return expected
        finally:
            live.close()
    finally:
        src.close()


def _matches(db_path: Path, counts: dict[str, int]) -> bool:
    conn = connect(db_path)
    try:
        return _sound(conn) and table_counts(conn) == counts
    finally:
        conn.close()


def _recover(db_path: Path, archived: Path, counts: dict[str, int], deadline: float) -> str:
    """After a failed replacement: copy the archive back only if the workspace no longer matches it."""
    try:
        if _matches(db_path, counts):
            return "The current workspace was not changed."
        replace_workspace(db_path, archived, deadline)
        return "The current workspace was put back from the archive just made."
    except Exception:
        return f"The workspace could not be put back automatically. Restore archive {archived.stem} from Workspace."


Prepare = Callable[[Path, int], Path]


def switch_workspace(
    db_path: Path,
    gate: WorkspaceGate,
    prepare: Prepare,
    busy_check: Callable[[], str | None] = lambda: None,
    deadline: float = BACKUP_DEADLINE_SECONDS,
    drain_timeout: float = DRAIN_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Archive, prepare, and replace the workspace with the gate held throughout."""
    with gate.exclusive(drain_timeout):
        reason = busy_check()
        if reason is not None:
            raise WorkspaceError("WORKSPACE_BUSY", reason, "check")
        archived, counts, version = archive_workspace(db_path, deadline)
        with tempfile.TemporaryDirectory(dir=archive_dir(db_path), ignore_cleanup_errors=True) as d:
            try:
                prepared = prepare(Path(d), version)
            except Exception as exc:
                # Nothing has touched the workspace yet.
                message = exc.message if isinstance(exc, WorkspaceError) else str(exc)
                raise WorkspaceError(
                    "WORKSPACE_INIT_FAILED", f"{message} The current workspace was not changed.", "init"
                ) from exc
            try:
                replace_workspace(db_path, prepared, deadline)
            except Exception as exc:
                note = _recover(db_path, archived, counts, deadline)
                playback.clear_cache()
                raise WorkspaceError(
                    "WORKSPACE_INIT_FAILED", f"The new workspace could not be opened ({exc}). {note}", "replace"
                ) from exc
        playback.clear_cache()
        conn = connect(db_path)
        try:
            current = summary(conn)
        finally:
            conn.close()
        return {"archived": describe_archive(archived), "current": current}


def start_fresh(db_path: Path, gate: WorkspaceGate, **kw: Any) -> dict[str, Any]:
    return switch_workspace(db_path, gate, prepare_fresh, **kw)


def archive_path(db_path: Path, archive_id: str) -> Path:
    path = archive_dir(db_path) / (archive_id + ".sqlite3")
    if not ARCHIVE_ID.match(archive_id) or not path.is_file():
        raise WorkspaceError("ARCHIVE_NOT_FOUND", f"There is no archive named {archive_id}.")
    return path


def restore_archive(db_path: Path, gate: WorkspaceGate, archive_id: str, **kw: Any) -> dict[str, Any]:
    source = archive_path(db_path, archive_id)
    result = switch_workspace(db_path, gate, lambda work, version: prepare_restore(work, source, version), **kw)
    result["restored"] = archive_id
    return result


def describe_archive(path: Path) -> dict[str, Any]:
    st = path.stat()
    info: dict[str, Any] = {
        "archive_id": path.stem,
        "created_at": datetime.fromtimestamp(st.st_mtime, timezone.utc).isoformat(),
        "size_bytes": st.st_size,
    }
    try:
        conn = _open_ro(path)
        try:
            info.update(summary(conn))
        finally:
            conn.close()
    except sqlite3.Error:
        info["unreadable"] = True
    return info


def list_archives(db_path: Path) -> list[dict[str, Any]]:
    d = archive_dir(db_path)
    if not d.is_dir():
        return []
    paths = [p for p in d.glob("workspace-*.sqlite3") if ARCHIVE_ID.match(p.stem)]
    return [describe_archive(p) for p in sorted(paths, key=lambda p: p.stem, reverse=True)]


def workspace_status(db_path: Path, gate: WorkspaceGate, busy_check: Callable[[], str | None] = lambda: None) -> dict[str, Any]:
    conn = connect(db_path)
    try:
        active = active_run(conn)
        current = summary(conn)
    finally:
        conn.close()
    reason = BUSY_MESSAGE if active is not None else busy_check()
    if reason is None and gate.switching:
        reason = SWITCHING_MESSAGE
    return {
        "current": current,
        "active_run": active,
        "can_switch": reason is None,
        "blocked_reason": reason,
        "archives": list_archives(db_path),
    }
