"""API tests for task 15.6: input restriction, testkit import boundary, 409 error codes.

Requirements 1.11, 9.15, 10.15, 28.3, 25.10. Fills gaps left by the 15.1 to 15.5 files.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import ghostshift.api as api_pkg
import ghostshift.services as services_pkg
from ghostshift.api.errors import STATUS_BY_CODE
from ghostshift.api.main import create_app

from .test_plans_config_history import (
    StubProvider,
    assert_error,
    complete_comparable_run,
    config_snapshot_id,
    create,
)
from .test_runs import new_run, post, started
from .test_snapshot_events import paused_at


@pytest.fixture()
def db_path(tmp_path):
    return tmp_path / "boundary.sqlite3"


@pytest.fixture()
def client(db_path):
    with TestClient(create_app(db_path, StubProvider())) as c:
        yield c


# --------------------------------------------------------- input restriction

FORBIDDEN = [
    {"scenario": "stress"},
    {"package_volume": 100},
    {"package_count": 100},
    {"defect_range": [1, 2]},
    {"duration_range": [1, 2]},
]


@pytest.mark.parametrize("extra", FORBIDDEN, ids=lambda e: next(iter(e)))
def test_playback_rejects_forbidden_fields(client, extra) -> None:
    run_id = started(client)
    assert_error(post(client, run_id, "playback", json={"speed": 2, **extra}), 422, "VALIDATION_ERROR")
    assert_error(post(client, run_id, "playback", json=extra), 422, "VALIDATION_ERROR")


@pytest.mark.parametrize("extra", FORBIDDEN, ids=lambda e: next(iter(e)))
def test_plan_bodies_reject_package_volume_and_all_forbidden_fields(client, extra) -> None:
    assert_error(
        client.post("/api/plans", json={"window_length": 5, "basis": "baseline", **extra}),
        422, "VALIDATION_ERROR",
    )
    plan_id = create(client)["plan_id"]
    assert_error(
        client.post(f"/api/plans/{plan_id}/changes", json={"basis": "baseline", **extra}),
        422, "VALIDATION_ERROR",
    )


def test_every_post_body_model_forbids_extras() -> None:
    from pydantic import BaseModel

    from ghostshift.api import schemas

    models = [m for m in vars(schemas).values()
              if isinstance(m, type) and issubclass(m, BaseModel) and m is not BaseModel
              and m.__module__ == schemas.__name__]
    assert models
    for model in models:
        assert model.model_config.get("extra") == "forbid", model.__name__
        fields = set(model.model_fields)
        assert not fields & {"scenario", "package_volume", "package_count",
                             "defect_range", "duration_range"}, model.__name__


def test_scenario_query_parameter_is_ignored(client) -> None:
    # Design: unknown query parameters are not rejected; they have no effect.
    plain = client.get("/api/config").json()
    assert client.get("/api/config", params={"scenario": "stress"}).json() == plain
    assert client.get("/api/history", params={"window": 5, "scenario": "x"}).json() == \
        client.get("/api/history", params={"window": 5}).json()

    resp = client.post("/api/plans", params={"scenario": "stress", "package_count": 10},
                       json={"window_length": 5, "basis": "baseline"})
    assert resp.status_code == 201
    run_id = resp.json()["run_id"]
    started_run = post(client, run_id, "start", params={"scenario": "stress"})
    assert started_run.status_code == 200
    counters = started_run.json()["snapshot"]["counters"]
    # processed overlaps accepted, so only the four disjoint states sum to the package count.
    assert counters["awaiting_inspection"] + counters["accepted"] + counters["queued"] \
        + counters["in_service"] == 5000
    cfg = client.get("/api/config", params={"scenario": "stress"}).json()["scenario"]
    assert cfg["package_count"] == 5000


# ------------------------------------------------------------ import boundary

FORBIDDEN_MODULE = "ghostshift.engine.testkit"


def _package_dir(pkg) -> Path:
    return Path(pkg.__file__).resolve().parent


def _module_name(path: Path, root: Path, root_name: str) -> tuple[str, bool]:
    rel = path.relative_to(root).with_suffix("")
    parts = [root_name, *rel.parts]
    is_pkg = parts[-1] == "__init__"
    if is_pkg:
        parts.pop()
    return ".".join(parts), is_pkg


def find_testkit_imports(source: str, module: str, is_package: bool) -> list[str]:
    """Return offending import statements in ``source`` (absolute and relative forms)."""
    bad: list[str] = []
    pkg_parts = module.split(".") if is_package else module.split(".")[:-1]
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name == FORBIDDEN_MODULE or a.name.startswith(FORBIDDEN_MODULE + "."):
                    bad.append(f"import {a.name}")
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                keep = len(pkg_parts) - (node.level - 1)
                base_parts = pkg_parts[:keep] if keep > 0 else []
                base = ".".join(base_parts + ([node.module] if node.module else []))
            else:
                base = node.module or ""
            candidates = [base] + [f"{base}.{a.name}" for a in node.names]
            if any(c == FORBIDDEN_MODULE or c.startswith(FORBIDDEN_MODULE + ".") for c in candidates):
                bad.append(f"from {'.' * node.level}{node.module or ''} import "
                           f"{', '.join(a.name for a in node.names)}")
    return bad


def test_boundary_detector_covers_import_forms() -> None:
    mod = "ghostshift.services.x"
    assert find_testkit_imports("import ghostshift.engine.testkit", mod, False)
    assert find_testkit_imports("import ghostshift.engine.testkit as t", mod, False)
    assert find_testkit_imports("from ghostshift.engine.testkit import X", mod, False)
    assert find_testkit_imports("from ghostshift.engine import testkit", mod, False)
    assert find_testkit_imports("from ..engine import testkit", mod, False)
    assert find_testkit_imports("from ..engine.testkit import X", mod, False)
    assert find_testkit_imports("from ghostshift.engine import testkit", "ghostshift.api", True)
    assert find_testkit_imports("from .testkit import X", "ghostshift.engine.y", False)
    assert not find_testkit_imports("from ghostshift.engine import units", mod, False)
    assert not find_testkit_imports("from ..engine.units import X", mod, False)
    assert not find_testkit_imports("import ghostshift.engine.config", mod, False)


@pytest.mark.parametrize("pkg", [api_pkg, services_pkg], ids=["api", "services"])
def test_api_and_services_never_import_testkit(pkg) -> None:
    root = _package_dir(pkg)
    files = sorted(root.rglob("*.py"))
    assert files
    offenders = {}
    for path in files:
        module, is_pkg = _module_name(path, root, pkg.__name__)
        bad = find_testkit_imports(path.read_text(encoding="utf-8"), module, is_pkg)
        if bad:
            offenders[str(path)] = bad
    assert not offenders, offenders


# ------------------------------------------------------------------ 409 codes


def _active_run_exists(client, db_path):
    started(client)
    return post(client, new_run(client), "start")


def _stale_forecast(client, db_path):
    run_id = new_run(client)
    complete_comparable_run(db_path, config_snapshot_id(db_path))
    return post(client, run_id, "start")


def _already_started(client, db_path):
    return post(client, started(client), "start")


def _illegal_transition(client, db_path):
    return post(client, new_run(client), "pause")


def _plan_frozen(client, db_path):
    plan = create(client)
    assert post(client, plan["run_id"], "start").status_code == 200
    return client.post(f"/api/plans/{plan['plan_id']}/changes", json={"basis": "baseline"})


def _run_not_completed(client, db_path):
    return client.get(f"/api/runs/{new_run(client)}/summary")


def _cursor_ahead(client, db_path):
    run_id, _, cursor = paused_at(client, db_path)
    return client.get(f"/api/runs/{run_id}/events", params={"after": cursor + 1})


def _not_planned(client, db_path):
    first = create(client)
    complete_comparable_run(db_path, config_snapshot_id(db_path))
    assert client.post(f"/api/plans/{first['plan_id']}/refresh").status_code == 201
    return client.post(f"/api/plans/{first['plan_id']}/refresh")


def _basis_unavailable(client, db_path):
    plan_id = create(client)["plan_id"]
    return client.post(f"/api/plans/{plan_id}/changes", json={"basis": "neural"})


def _workspace_busy(client, db_path):
    started(client)  # a running Run blocks Start fresh (DDR-18)
    return client.post("/api/workspace/fresh")


def _workspace_switching(client, db_path):
    with client.app.state.workspace_gate.exclusive(timeout=1):  # a switch holds the gate
        return client.post("/api/plans", json={"window_length": 5, "basis": "baseline"})


CASES = {
    "WORKSPACE_BUSY": _workspace_busy,
    "WORKSPACE_SWITCHING": _workspace_switching,
    "ACTIVE_RUN_EXISTS": _active_run_exists,
    "STALE_FORECAST": _stale_forecast,
    "ALREADY_STARTED": _already_started,
    "ILLEGAL_TRANSITION": _illegal_transition,
    "PLAN_FROZEN": _plan_frozen,
    "RUN_NOT_COMPLETED": _run_not_completed,
    "CURSOR_AHEAD": _cursor_ahead,
    "NOT_PLANNED": _not_planned,
    "BASIS_UNAVAILABLE": _basis_unavailable,
}


def test_every_409_code_has_a_case() -> None:
    codes_409 = {c for c, s in STATUS_BY_CODE.items() if s == 409}
    assert codes_409 == set(CASES)


@pytest.mark.parametrize("code", sorted(CASES))
def test_409_code_over_http_has_exact_error_body(client, db_path, code) -> None:
    body = assert_error(CASES[code](client, db_path), STATUS_BY_CODE[code], code)
    assert list(sorted(body)) == ["code", "details", "message"]
    assert body["message"]
    if code == "ACTIVE_RUN_EXISTS":
        assert body["details"]["active_run_id"]
    if code == "CURSOR_AHEAD":
        assert "snapshot" in body["details"]


@pytest.mark.parametrize("path", ["/api/nope", "/api/plans/missing", "/api/runs/missing"])
def test_404_body_shape(client, path) -> None:
    resp = client.get(path)
    assert resp.status_code == 404
    assert set(resp.json()) == {"code", "message", "details"}
