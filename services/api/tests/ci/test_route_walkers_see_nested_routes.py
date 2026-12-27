"""F001: the three repaired route walkers see routes inside included routers.

Each is driven with a small app that has a route two routers deep. The loop the
scripts used before sees none of the nested routes; the repaired collectors see
all of them, and an empty table is an error, not a pass.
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
    monkeypatch.setattr(walk, "walk_live", lambda routes, prefix="": (original(routes, prefix)[0][:1], []))
    live, problems = wiring.live_route_table(_nested_app())
    assert len(live) == 1
    assert any("not found by the route walk" in p for p in problems), problems


def test_mounted_app_matches_the_framework_walk(wiring):
    """The real app: the walk agrees with FastAPI's own route iterator and covers OpenAPI."""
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
