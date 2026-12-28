"""F001: the three repaired route walkers see routes inside included routers and mounted apps.

Each is driven with a small app that has a route two routers deep. The loop the
scripts used before sees none of the nested routes; the repaired collectors see
all of them, and an empty table is an error, not a pass.

The second half covers ``app.mount()``: a real mounted FastAPI sub-app, a mount
inside a mount, a known non-API mount, and a mount that cannot be read. The last
part proves the wiring script sends requests only to its safe allowlist.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.routing import APIRoute

from app.ci.check_endpoint_governance import collect_actual

REPO_ROOT = Path(__file__).resolve().parents[4]


def _load(name: str, rel: str):
    path = REPO_ROOT / rel
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def wiring():
    return _load("_f001_verify_api_wiring", "scripts/ci/verify_api_wiring.py")


@pytest.fixture(scope="module")
def dump():
    return _load("_f001_dump_and_assert_routes", "services/api/scripts/dump_and_assert_routes.py")


def _nested_app() -> FastAPI:
    app = FastAPI()
    inner = APIRouter(prefix="/inner")

    @inner.get("/planted")
    def planted():
        return {}

    @inner.post("/planted")
    def planted_post():
        return {}

    outer = APIRouter(prefix="/outer")
    outer.include_router(inner)
    app.include_router(outer, prefix="/api")

    @app.get("/top")
    def top():
        return {}

    return app


PLANTED = ("GET", "/api/outer/inner/planted")


def _old_loop_paths(app) -> set[str]:
    """What the pre-fix loops could see: direct children with a path."""
    return {r.path for r in app.routes if isinstance(r, APIRoute)}


def test_control_the_old_loop_misses_the_planted_route():
    import fastapi

    seen = _old_loop_paths(_nested_app())
    if tuple(int(x) for x in fastapi.__version__.split(".")[:2]) >= (0, 137):
        assert PLANTED[1] not in seen, "the old loop now sees nested routes: this control no longer proves anything"
    assert "/top" in seen


def test_endpoint_governance_sees_the_planted_route():
    actual = collect_actual(_nested_app())
    assert PLANTED in actual
    assert ("POST", PLANTED[1]) in actual
    assert ("GET", "/top") in actual


def test_wiring_gate_sees_the_planted_route(wiring):
    live, problems = wiring.live_route_table(_nested_app())
    assert problems == []
    assert PLANTED in {(r.method, r.path) for r in live}


def test_dump_sees_the_planted_route(dump):
    routes = dump.collect_routes(_nested_app())
    assert {"GET", "POST"} == {m for r in routes if r["path"] == PLANTED[1] for m in r["methods"]}


def test_zero_routes_is_an_error_not_a_pass(wiring, dump):
    empty = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)
    assert not empty.routes
    with pytest.raises(RuntimeError, match="0 routes"):
        collect_actual(empty)
    with pytest.raises(RuntimeError, match="0 routes"):
        dump.collect_routes(empty)
    live, problems = wiring.live_route_table(empty)
    assert live == [] and any("0 routes" in p for p in problems)


def test_wiring_gate_fails_when_the_walk_misses_a_documented_operation(wiring, monkeypatch):
    """Non-vacuity: if a framework change blinds the walk again, the gate goes red."""
    import app.ci.manufacturing_output_walk as walk

    original = walk.walk_live
    monkeypatch.setattr(walk, "walk_live", lambda routes, prefix="", mount="": (original(routes, prefix, mount)[0][:1], []))
    live, problems = wiring.live_route_table(_nested_app())
    assert len(live) == 1
    assert any("not found by the route walk" in p for p in problems), problems


def test_real_app_matches_the_framework_walk(wiring):
    """The real app (it has no app.mount() today): the walk agrees with FastAPI's own
    route iterator and covers OpenAPI. Mounts are covered by the tests below."""
    from fastapi.routing import iter_route_contexts

    from app.main import app

    live, problems = wiring.live_route_table(app)
    assert problems == []
    framework = sum(len((c.methods or set()) - {"HEAD", "OPTIONS"}) for c in iter_route_contexts(app.routes))
    http = [r for r in live if r.method != "WEBSOCKET"]  # the framework iterator gives websockets no method
    assert len(http) == framework
    assert len(live) - len(http) <= 5, "more websocket routes than expected: check the walk"
    assert len(live) > 1000, f"only {len(live)} routes: the walk is not descending"
    assert len(live) > 10 * len(_old_loop_paths(app))


# ---- app.mount(): real mounted sub-apps --------------------------------------

MOUNTED = ("GET", "/mounted/probe")
DEEP = ("GET", "/mounted/inner/deep/{item}")


def _mounted_app() -> FastAPI:
    """Parent app with a mounted FastAPI sub-app that itself mounts another."""
    inner = FastAPI()

    @inner.get("/deep/{item:int}")
    def deep(item: int):
        return {"item": item}

    sub = FastAPI()

    @sub.get("/probe")
    def probe():
        return {"mounted": True}

    sub.mount("/inner", inner)
    app = _nested_app()
    app.mount("/mounted", sub)
    return app


def _walk_before_the_mount_fix(routes, prefix: str = ""):
    """The shared walker as it stood at 37544b60: a mount has a path, so it was a leaf."""
    resolved, unresolved = [], []
    for route in routes:
        type_name = type(route).__name__
        if type_name == "_IncludedRouter":
            child = prefix + (getattr(route.include_context, "prefix", "") or "")
            nested, missed = _walk_before_the_mount_fix(route.original_router.routes, child)
            resolved += nested
            unresolved += missed
            continue
        path = getattr(route, "path", None)
        if path is None:
            unresolved.append((type_name, prefix))
            continue
        for method in (getattr(route, "methods", None) or set()) - {"HEAD", "OPTIONS"}:
            resolved.append((method, prefix + path))
    return resolved, unresolved


@pytest.mark.allow_missing_request_id  # toy apps have no request-id middleware
def test_the_mounted_route_really_responds():
    from fastapi.testclient import TestClient

    client = TestClient(_mounted_app())
    assert client.get("/mounted/probe").json() == {"mounted": True}
    assert client.get("/mounted/inner/deep/7").json() == {"item": 7}
    assert client.get(PLANTED[1]).status_code == 200


def test_control_the_walker_before_this_fix_missed_the_mount_silently():
    resolved, unresolved = _walk_before_the_mount_fix(_mounted_app().routes)
    assert PLANTED in resolved, "the control must still see included routers"
    assert not [path for _, path in resolved if path.startswith("/mounted")]
    assert unresolved == [], "it reported nothing: the routes vanished without a word"


def test_walker_sees_routes_under_a_mount_and_a_nested_mount():
    from app.ci.manufacturing_output_walk import walk_live, walk_mounts

    app = _mounted_app()
    live, unresolved = walk_live(app.routes)
    found = {(r.method, r.path): r for r in live}
    assert unresolved == []
    assert MOUNTED in found and found[MOUNTED].mount == "/mounted"
    assert DEEP in found and found[DEEP].mount == "/mounted/inner", "nested mount prefixes must accumulate"
    assert PLANTED in found and found[PLANTED].mount == "", "the include_router regression still holds"
    assert [(m.prefix, m.kind) for m in walk_mounts(app.routes)] == [("/mounted", "api"), ("/mounted/inner", "api")]


def _only_mount(app, path: str):
    """The app mounted at ``path``: a real starlette Mount, found without the walker."""
    from starlette.routing import Mount

    mounts = {m.path: m.app for m in app.routes if isinstance(m, Mount)}
    assert list(mounts) == [path], "the fixture must contain a real starlette Mount with a non-null path"
    return mounts[path]


def _declared_by(prefix: str, each) -> set:
    """What one app declares on itself: its OpenAPI operations and docs routes, prefixed by hand."""
    found = {("GET", prefix + p) for p in ("/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json")}
    for path, operations in each.openapi()["paths"].items():
        found |= {(verb.upper(), prefix + path) for verb in operations}
    return found


@pytest.mark.allow_missing_request_id  # toy apps have no request-id middleware
def test_walk_of_a_mounted_app_is_complete_against_two_independent_sources():
    """Not only "the planted route is present": the whole table, checked two ways.

    The real-app comparison above cannot cover this, because the real app has no
    app.mount(). Here the app does, and the walk must equal (1) the routes each
    app declares on itself, joined by hand with the mount prefixes, and (2) what
    the server actually answers over HTTP.
    """
    from fastapi.testclient import TestClient

    from app.ci.manufacturing_output_walk import walk_live

    app = _mounted_app()
    live, unresolved = walk_live(app.routes)
    walked = {(r.method, r.path) for r in live}
    assert unresolved == []

    sub = _only_mount(app, "/mounted")
    inner = _only_mount(sub, "/inner")
    declared = _declared_by("", app) | _declared_by("/mounted", sub) | _declared_by("/mounted/inner", inner)
    assert walked == declared, f"missing {sorted(declared - walked)}; extra {sorted(walked - declared)}"

    client = TestClient(app)
    get_paths = sorted(path for method, path in walked if method == "GET")
    assert [p for p in get_paths if client.get(p.replace("{item}", "7")).status_code != 200] == []
    assert client.get("/mounted/not-declared").status_code == 404
    assert len([path for _, path in walked if path.startswith("/mounted")]) == 10


def test_all_three_collectors_see_the_mounted_route(wiring, dump):
    app = _mounted_app()
    assert {MOUNTED, DEEP, PLANTED} <= set(collect_actual(app))
    live, problems = wiring.live_route_table(app)
    assert problems == [] and {MOUNTED, DEEP, PLANTED} <= {(r.method, r.path) for r in live}
    assert {MOUNTED[1], DEEP[1], PLANTED[1]} <= {r["path"] for r in dump.collect_routes(app)}


def test_mounted_routes_are_checked_against_the_child_schema_not_the_parent():
    from app.ci.manufacturing_output_walk import mounted_schemas, openapi_operations, reconcile, walk_live

    app = _mounted_app()
    live, _ = walk_live(app.routes)
    assert MOUNTED not in openapi_operations(app.openapi()), "the parent document never lists mounted routes"
    schemas = mounted_schemas(app.routes)
    assert sorted(schemas) == ["/mounted", "/mounted/inner"]
    assert reconcile(live, app.openapi(), schemas) == []
    # a route the child documents but the walk lost is reported against the child
    lost = [r for r in live if (r.method, r.path) != MOUNTED]
    assert reconcile(lost, app.openapi(), schemas) == ["openapi-only GET /mounted/probe"]


def test_wiring_gate_fails_when_the_walk_loses_a_mounted_operation(wiring, monkeypatch):
    import app.ci.manufacturing_output_walk as walk

    original = walk.walk_live

    def without_mounted(routes, prefix="", mount=""):
        live, unresolved = original(routes, prefix, mount)
        return [r for r in live if (r.method, r.path) != MOUNTED], unresolved

    monkeypatch.setattr(walk, "walk_live", without_mounted)
    _, problems = wiring.live_route_table(_mounted_app())
    assert any("mounted app '/mounted'" in p and "/mounted/probe" in p for p in problems), problems


def test_known_non_api_mount_is_listed_apart_from_an_unreadable_one(wiring, dump, tmp_path):
    from starlette.middleware.wsgi import WSGIMiddleware
    from starlette.staticfiles import StaticFiles

    from app.ci.manufacturing_output_walk import walk_live, walk_mounts

    app = _mounted_app()
    app.mount("/static", StaticFiles(directory=str(tmp_path)))
    live, unresolved = walk_live(app.routes)
    assert unresolved == [], "a static-file mount is a known non-API mount, not a failure"
    assert ("/static", "StaticFiles", "non_api") in [(m.prefix, m.app_type, m.kind) for m in walk_mounts(app.routes)]
    assert wiring.live_route_table(app)[1] == []

    app.mount("/legacy", WSGIMiddleware(lambda environ, start_response: []))
    live, unresolved = walk_live(app.routes)
    assert [(u.type_name, u.prefix) for u in unresolved] == [("Mount[WSGIMiddleware]", "/legacy")]
    assert MOUNTED in {(r.method, r.path) for r in live}, "the readable mounts are still walked"
    _, problems = wiring.live_route_table(app)
    assert any("Mount[WSGIMiddleware] at '/legacy'" in p for p in problems), problems
    with pytest.raises(RuntimeError, match="could not descend"):
        collect_actual(app)
    with pytest.raises(RuntimeError):
        dump.collect_routes(app)


# ---- discovery is not probing --------------------------------------------------

def _app_with_recording_handlers() -> tuple[FastAPI, dict]:
    calls = {"unsafe": 0, "unsafe_id": 0, "mounted": 0, "health": 0}
    sub = FastAPI()

    @sub.get("/danger")
    def mounted_danger():
        calls["mounted"] += 1
        return {}

    app = FastAPI()

    @app.get("/health")
    def health():
        calls["health"] += 1
        return {"ok": True}

    @app.get("/api/health")
    def api_health():
        return {"ok": True}

    @app.get("/api/jobs/purge")
    def purge():
        calls["unsafe"] += 1
        return {}

    @app.get("/api/jobs/{job_id}/cancel")
    def cancel(job_id: str):
        calls["unsafe_id"] += 1
        return {}

    app.mount("/mounted", sub)
    return app, calls


@pytest.mark.allow_missing_request_id  # toy apps have no request-id middleware
def test_discovered_handlers_outside_the_allowlist_get_zero_requests(wiring):
    app, calls = _app_with_recording_handlers()
    live, problems = wiring.live_route_table(app)
    paths = {r.path for r in live}
    assert problems == []
    assert {"/api/jobs/purge", "/api/jobs/{job_id}/cancel", "/mounted/danger", "/health"} <= paths, "all are discovered"

    health = wiring.check_no_import_errors_in_routes(app)
    critical = wiring.check_critical_endpoints(app)

    assert health.passed and critical.passed, (health.message, critical.message)
    assert calls["unsafe"] == 0 and calls["unsafe_id"] == 0 and calls["mounted"] == 0
    assert calls["health"] == 2, "the safe control is probed once by each check"
    assert "Probed 4 allowlisted route(s)" in health.message


def test_probe_targets_are_exactly_the_allowlist(wiring):
    app, _ = _app_with_recording_handlers()
    live, _ = wiring.live_route_table(app)
    assert wiring.SAFE_PROBE_PATHS == ("/health", "/api/health", "/docs", "/openapi.json")
    assert wiring.safe_probe_targets(live) == (list(wiring.SAFE_PROBE_PATHS), [])
    assert all("{" not in path for path in wiring.SAFE_PROBE_PATHS), "no path needs a made-up id"


def test_an_allowlisted_path_the_app_does_not_serve_fails_the_check(wiring):
    app = FastAPI()

    @app.get("/health")
    def health():
        return {}

    result = wiring.check_no_import_errors_in_routes(app)
    assert not result.passed and "/api/health" in result.message


def test_the_wiring_script_sends_requests_only_through_the_allowlist():
    """Source check: no request path is built from a discovered route."""
    source = (REPO_ROOT / "scripts" / "ci" / "verify_api_wiring.py").read_text(encoding="utf-8")
    assert "test-id-123" not in source and ".replace(\"{\"" not in source
    assert source.count("client.get(") == 2 and source.count("client.post(") == 1
