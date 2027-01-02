"""WO-ROUTE-TRUTH-1 (TH-02): every route gate reads the real route table.

On FastAPI 0.137 an included router is a wrapper object, so a plain loop over
``app.routes`` sees 6 or 10 of the 1,157 routes. The conflict gate parsed a
manifest that holds no specs and checked 0 routes; the routing-truth endpoint
reported 6. Each gate now reads the table through a walker and fails when the
table is blind: empty, holding a node the walker cannot read, or disagreeing
with the app's OpenAPI document (``assert_not_blind``).

T1 endpoint, T2 conflict gate on the real app, T3 planted duplicates, T4
blindness, T5 stale baseline, T6 routing-truth gate, T7 the naive-walk guard.
"""
from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi import APIRouter, FastAPI, WebSocket
from fastapi.testclient import TestClient

from app.ci import manufacturing_output_walk as mow
_guard_spec = importlib.util.spec_from_file_location(
    "_route_walk_guard", Path(__file__).with_name("test_no_naive_route_walk.py"))
guard = importlib.util.module_from_spec(_guard_spec)
_guard_spec.loader.exec_module(guard)

API = Path(__file__).resolve().parents[2]
REPO_ROOT = API.parents[1]
TRUTH_FILE = API / "app" / "data" / "endpoint_truth.json"

# The 14 exact method+path duplicates on main a9a4d806 (ledger row 164).
SAME_FUNCTION_TWICE = {
    "GET /api/instrument/tuning-machine/post-heights",
    "GET /api/instrument/tuning-machine/string-trees",
    "POST /api/instrument/tuning-machine",
    "POST /api/instrument/tuning-machine/required-height",
    "POST /api/saw/batch/approve",
    "POST /api/saw/batch/plan",
    "POST /api/saw/batch/spec",
}
TWO_HANDLERS = {
    "GET /api/_meta/routing-truth",
    "GET /api/health",
    "GET /api/instrument/soundhole/types",
    "POST /api/instrument/nut-compensation",
    "POST /api/instrument/nut-compensation/compare",
    "POST /api/instrument/soundhole",
    "POST /api/instrument/soundhole/check-position",
}
EXPECTED_CONFLICTS = SAME_FUNCTION_TWICE | TWO_HANDLERS


def _load(name: str, rel: str):
    """Scripts under scripts/ are not packages; load them as the F001 tests do."""
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, REPO_ROOT / rel)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def conflicts_mod():
    return _load("_rt1_check_route_conflicts", "scripts/ci/check_route_conflicts.py")


def wiring_mod():
    return _load("_rt1_verify_api_wiring", "scripts/ci/verify_api_wiring.py")


def truth_gate_mod():
    return _load("_rt1_check_routing_truth", "services/api/scripts/check_routing_truth.py")


def offline_truth_mod():
    return _load("_rt1_governance_routing_truth", "scripts/governance/check_routing_truth.py")


def witness_mod():
    return _load("_rt1_routing_truth_witness", "scripts/ci/routing_truth_witness.py")


@pytest.fixture(scope="module")
def real_app():
    from app.main import app
    return app


@pytest.fixture(scope="module")
def live_pairs(real_app):
    live, unresolved = mow.walk_live(real_app.routes)
    assert live and not unresolved
    return {(r.method, r.path) for r in live}


def _small_app(*extra: APIRouter) -> FastAPI:
    """A route two routers deep, a websocket, and any extra routers."""
    inner = APIRouter(prefix="/inner")

    @inner.get("/a")
    def a():
        return {}

    @inner.get("/items/{item_id}")
    def item(item_id: int):
        return {}

    outer = APIRouter(prefix="/outer")
    outer.include_router(inner)
    sockets = APIRouter()

    @sockets.websocket("/ws/probe")
    async def probe(ws: WebSocket):
        await ws.close()

    app = FastAPI()
    app.include_router(outer, prefix="/api")
    app.include_router(sockets)
    for router in extra:
        app.include_router(router)
    return app


def _plain_loop_walk(routes):
    """What the blind gates saw: top-level objects only."""
    found = [
        mow.LiveRoute(method, path, "", None, None, True, "APIRoute")
        for method, path in mow.naive_walk(routes)
    ]
    return found, []


def _empty_walk(routes):
    return [], []


class _IncludedRouter:
    """A wrapper the walker cannot descend (no original_router)."""
    path = None
    include_context = None
    original_router = None


# ---------------------------------------------------------------- T1 endpoint

def _endpoint_pairs(routes: list[dict]) -> set[tuple[str, str]]:
    return {(method, route["path"]) for route in routes for method in route["methods"]}


def test_t1_routing_truth_endpoint_sees_the_app(real_app, live_pairs):
    body = TestClient(real_app).get("/api/_meta/routing-truth").json()
    assert body["count"] == len(body["routes"])
    assert _endpoint_pairs(body["routes"]) == live_pairs, (
        f"endpoint reports {body['count']} routes; walk_live sees {len(live_pairs)} method+path pairs"
    )


def test_t1_endpoint_keeps_its_shape(real_app):
    routes = TestClient(real_app).get("/api/_meta/routing-truth").json()["routes"]
    assert all(set(r) == {"path", "methods", "name", "endpoint"} for r in routes)
    assert [r["path"] for r in routes] == sorted(r["path"] for r in routes)
    assert not any({"HEAD", "OPTIONS"} & set(r["methods"]) for r in routes)
    paths = {r["path"] for r in routes}
    assert "/api/cam/guitar/om/download/{file_path}" in paths  # path_format, as OpenAPI writes it
    assert {("WEBSOCKET", "/ws/live"), ("WEBSOCKET", "/ws/monitor")} <= _endpoint_pairs(routes)


def test_d2_framework_walker_matches_walk_live():
    """The endpoint uses iter_route_contexts, not app.ci. Same pairs as walk_live.

    Goes red if an app.mount() is added, or a websocket is included under a
    prefix (FastAPI 0.137.2 gives a websocket context an empty path, and the
    endpoint falls back to the route's own path, which has no prefix).
    """
    from app.governance.governance_consolidated_router import _get_routes_from_app

    app = _small_app()
    live, _ = mow.walk_live(app.routes)
    assert _endpoint_pairs(_get_routes_from_app(app)) == {(r.method, r.path) for r in live}


# ---------------------------------------------------------- T2 conflict gate

def test_t2_conflict_gate_reports_exactly_the_fourteen(real_app, live_pairs):
    report = conflicts_mod().check_live(real_app)
    assert report.route_count == 1157 and len(live_pairs) == 1143
    assert set(report.conflicts) == EXPECTED_CONFLICTS
    assert report.new == [] and report.stale == [] and report.passed
    same = {key for key, routes in report.conflicts.items() if all(r.endpoint is routes[0].endpoint for r in routes)}
    assert same == SAME_FUNCTION_TWICE


def test_t2_conflict_gate_as_the_workflow_runs_it():
    """api_wiring_gate.yml: cd services/api && python ../../scripts/ci/check_route_conflicts.py"""
    done = subprocess.run(
        [sys.executable, "../../scripts/ci/check_route_conflicts.py"],
        cwd=API, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600,
    )
    out = done.stdout + done.stderr
    assert done.returncode == 0, out[-3000:]
    assert "1157 routes" in out and "14 known conflicts" in out, out[-3000:]


def test_t2_wiring_check_reports_the_real_count(real_app):
    result = wiring_mod().check_route_conflicts(app=real_app)
    assert result.passed, result.message
    assert "14 known conflicts" in result.message and "1157 routes" in result.message, result.message


# ------------------------------------------------------ T3 planted duplicate

def _duplicate(path: str) -> APIRouter:
    twin = APIRouter()

    @twin.get(path)
    def other():
        return {"twin": True}

    return twin


@pytest.mark.parametrize("path", ["/api/outer/inner/a", "/api/outer/inner/items/{other_name}"])
def test_t3_planted_duplicate_is_red(path):
    mod = conflicts_mod()
    assert mod.check_live(_small_app(), baseline=set()).passed
    report = mod.check_live(_small_app(_duplicate(path)), baseline=set())
    assert not report.passed and len(report.new) == 1, report.new


def test_t3_planted_duplicate_is_red_in_verify_api_wiring():
    wiring = wiring_mod()
    assert wiring.check_route_conflicts(app=_small_app(), baseline=set()).passed
    result = wiring.check_route_conflicts(app=_small_app(_duplicate("/api/outer/inner/a")), baseline=set())
    assert not result.passed and "NEW route conflict" in result.message, result.message


# ---------------------------------------------------------- T4 blindness

@pytest.mark.parametrize("walk", [_plain_loop_walk, _empty_walk], ids=["plain_loop", "empty"])
def test_t4_blind_walk_fails_the_conflict_gate(real_app, walk):
    with pytest.raises(mow.BlindRouteTable, match="non-vacuity"):
        conflicts_mod().check_live(real_app, walk=walk)


@pytest.mark.parametrize("walk", [_plain_loop_walk, _empty_walk], ids=["plain_loop", "empty"])
def test_t4_blind_walk_fails_the_wiring_check(real_app, walk):
    result = wiring_mod().check_route_conflicts(app=real_app, walk=walk)
    assert not result.passed and "non-vacuity" in result.message, result.message


@pytest.mark.parametrize("walk", [_plain_loop_walk, _empty_walk], ids=["plain_loop", "empty"])
def test_t4_blind_walk_fails_the_offline_truth_gate(real_app, walk):
    with pytest.raises(mow.BlindRouteTable, match="non-vacuity"):
        offline_truth_mod()._actual_pairs(real_app, walk=walk)


@pytest.mark.parametrize("walk", [_plain_loop_walk, _empty_walk], ids=["plain_loop", "empty"])
def test_t4_blind_walk_fails_the_witness(real_app, walk):
    lines = witness_mod().witness_lines(real_app, walk=walk)
    assert lines[0] == "status=BLIND" and any("non-vacuity" in line for line in lines), lines


def test_t4_unresolvable_wrapper_is_red():
    app = _small_app()
    app.router.routes.append(_IncludedRouter())
    with pytest.raises(mow.BlindRouteTable, match="could not read 1 node"):
        mow.assert_not_blind(app)


def test_t4_real_app_is_not_blind(real_app):
    assert len(mow.assert_not_blind(real_app)) == 1157


# -------------------------------------------------------- T5 stale baseline

def test_t5_stale_baseline_entry_is_red(real_app):
    report = conflicts_mod().check_live(real_app, baseline=EXPECTED_CONFLICTS | {"GET /api/no-such-route"})
    assert report.stale == ["GET /api/no-such-route"] and not report.passed


def test_t5_preview_entry_is_gone():
    import json

    baseline = json.loads((API / "app" / "ci" / "route_conflicts_baseline.json").read_text(encoding="utf-8"))
    assert set(baseline["allowed_conflicts"]) == EXPECTED_CONFLICTS


# ------------------------------------------------------- T6 routing truth

def _run_truth_gate(monkeypatch, capsys, runtime: dict, openapi: dict) -> tuple[int, str]:
    gate = truth_gate_mod()

    def fetch(url, timeout_s=10):
        if url.endswith("/openapi.json"):
            return openapi
        if url.endswith("/api/_meta/routing-truth"):
            return runtime
        raise RuntimeError(f"unexpected url {url}")

    monkeypatch.setattr(gate, "_fetch_json", fetch)
    monkeypatch.setenv("ROUTING_TRUTH_TRUTH_FILE", str(TRUTH_FILE))
    monkeypatch.delenv("ROUTING_TRUTH_ENDPOINT_PATH", raising=False)
    code = gate.main()
    return code, capsys.readouterr().out


@pytest.fixture(scope="module")
def real_runtime(real_app):
    client = TestClient(real_app)
    return client.get("/api/_meta/routing-truth").json(), client.get("/openapi.json").json()


def test_t6_truth_gate_passes_on_the_real_table(monkeypatch, capsys, real_runtime):
    runtime, openapi = real_runtime
    code, out = _run_truth_gate(monkeypatch, capsys, runtime, openapi)
    assert code == 0, out
    assert "Missing(required): 0" in out and "Expected(required): 6" in out, out
    assert "Undocumented: 1060" in out and "... and 1040 more" in out, out


def test_t6_missing_required_route_is_red(monkeypatch, capsys, real_runtime):
    runtime, openapi = real_runtime
    cut = {**runtime, "routes": [r for r in runtime["routes"] if r["path"] != "/api/saw/batch/plan"]}
    code, out = _run_truth_gate(monkeypatch, capsys, cut, openapi)
    assert code != 0 and "/api/saw/batch/plan" in out, out


def test_t6_openapi_path_missing_from_the_endpoint_is_red(monkeypatch, capsys, real_runtime):
    runtime, openapi = real_runtime
    planted = {**openapi, "paths": {**openapi["paths"], "/api/planted/only-in-openapi": {"get": {}}}}
    code, out = _run_truth_gate(monkeypatch, capsys, runtime, planted)
    assert code != 0 and "/api/planted/only-in-openapi" in out and "non-vacuity" in out, out


# What the endpoint returned on main a9a4d806: the six top-level APIRoutes.
# They include every required route, so the gate passed on them.
BLIND_ENDPOINT_PATHS = {
    "/health", "/api/health", "/api/_meta/routing-truth",
    "/api/saw/batch/spec", "/api/saw/batch/plan", "/api/saw/batch/approve",
}


@pytest.mark.parametrize("keep", [lambda r: False, lambda r: r["path"] in BLIND_ENDPOINT_PATHS],
                         ids=["empty", "the_six_it_reported"])
def test_t4_blind_endpoint_fails_the_truth_gate(monkeypatch, capsys, real_runtime, keep):
    runtime, openapi = real_runtime
    blind = {"routes": [r for r in runtime["routes"] if keep(r)]}
    blind["count"] = len(blind["routes"])
    code, out = _run_truth_gate(monkeypatch, capsys, blind, openapi)
    assert code != 0 and "non-vacuity" in out, out


# ---------------------------------------------------------------- T7 guard

PLAIN_LOOP = "\n\ndef _planted():\n    return [r for r in app.routes]\n"


@pytest.mark.parametrize("rel", [
    "services/api/app/governance/governance_consolidated_router.py",
    "services/api/tests/test_endpoint_truth_gate.py",
    "scripts/ci/routing_truth_witness.py",
])
def test_t7_planted_plain_loop_turns_the_guard_red(rel):
    source = (REPO_ROOT / rel).read_text(encoding="utf-8")
    found = guard.scan_repo(overrides={rel: source + PLAIN_LOOP})
    assert rel in found and rel not in guard.KNOWN


def test_t7_client_app_routes_is_caught():
    assert guard.naive_uses("for r in client.app.routes:\n    pass\n") == [1]
    assert guard.naive_uses("n = len(request.app.routes)\n") == [1]


def test_t7_known_entry_for_a_clean_file_is_red():
    rel = "services/api/app/main.py"
    assert rel in guard.KNOWN
    clean = "x = 1\n"
    assert rel not in guard.scan_repo(overrides={rel: clean})
    assert guard.stale_known(guard.scan_repo(overrides={rel: clean})) == [rel]


def test_t7_guard_scans_app_and_tests():
    assert {"services/api/app", "services/api/tests"} <= set(guard.SCAN_DIRS)
