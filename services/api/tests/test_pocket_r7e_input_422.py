"""POCKET-R7e: a planner input outside its range is 422 naming the limit, not 500.

Reproduced on /plan (owner order 2026-12-08): feed_xy 0, margin -1,
slowdown_feed_pct 10 and 100, corner_radius_min 0 and 99 all returned 500 from
a ValueError raised by the planner's input checks.

slowdown_feed_pct 100 and corner_radius_min 0 are valid and mean "off" (the
section 8.2 acceptance test needs 100). Only the planner's own input checks
(PlannerInputError) become 422; any other error stays a 500 so a real defect
still shows.
"""
from __future__ import annotations

import ast
import importlib
import io
from pathlib import Path

import pytest

from _pocket_cut_metrics import RECT_100x60

BODY = {"loops": [{"pts": RECT_100x60}], "tool_d": 6.0, "feed_xy": 1200.0}
APP = Path(__file__).resolve().parents[1] / "app"

REFUSED = [
    pytest.param("feed_xy", 0, ("50.0", "10000.0"), id="feed_xy-0"),
    pytest.param("margin", -1, ("non-negative",), id="margin-neg"),
    pytest.param("slowdown_feed_pct", 10, ("20.0", "100.0"), id="slowdown-10"),
    pytest.param("corner_radius_min", 99, ("0.5", "25.0"), id="corner-99"),
]


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app, raise_server_exceptions=False)


def _refused(r, limit_words):
    assert r.status_code == 422, r.text
    detail = r.json()["detail"]
    assert detail["reason"] == "PLANNER_INPUT_OUT_OF_RANGE", detail
    for w in limit_words:
        assert w in detail["message"], detail


@pytest.mark.parametrize("name, value, limit_words", REFUSED)
def test_plan_refuses_an_out_of_range_input_with_422(client, name, value, limit_words):
    _refused(client.post("/api/cam/pocket/adaptive/plan", json={**BODY, name: value}), limit_words)


def test_slowdown_100_is_valid_and_means_off(client):
    r = client.post("/api/cam/pocket/adaptive/plan", json={**BODY, "slowdown_feed_pct": 100})
    assert r.status_code == 200, r.text
    j = r.json()
    cuts = [m for m in j["moves"] if m["code"] == "G1" and "x" in m]
    assert cuts and {m["f"] for m in cuts} == {1200.0}
    assert not [o for o in j["overlays"] if o.get("kind") == "slowdown"]


def test_corner_radius_0_is_valid_and_means_off(client):
    r = client.post("/api/cam/pocket/adaptive/plan", json={**BODY, "corner_radius_min": 0})
    assert r.status_code == 200, r.text
    j = r.json()
    assert not [m for m in j["moves"] if m["code"] in ("G2", "G3")]
    assert not [o for o in j["overlays"] if o.get("kind") in ("fillet", "tight_radius")]


def test_defaults_still_slow_down_and_fillet(client):
    """Control: 'off' is not what the defaults do."""
    j = client.post("/api/cam/pocket/adaptive/plan", json=BODY).json()
    kinds = {o.get("kind") for o in j["overlays"]}
    assert {"slowdown", "fillet"} <= kinds, kinds


def test_sim_refuses_with_422(client):
    _refused(client.post("/api/cam/pocket/adaptive/sim", json={**BODY, "margin": -1}), ("non-negative",))


def _dxf_rect() -> bytes:
    import ezdxf

    doc = ezdxf.new("R2000")
    doc.modelspace().add_lwpolyline(RECT_100x60, close=True, dxfattribs={"layer": "GEOMETRY"})
    s = io.StringIO()
    doc.write(s)
    return s.getvalue().encode()


def test_plan_from_dxf_refuses_with_422(client):
    r = client.post("/api/cam/pocket/adaptive/plan_from_dxf", data={"tool_d": "6.0", "margin": "-1"},
                    files={"file": ("p.dxf", io.BytesIO(_dxf_rect()), "application/dxf")})
    _refused(r, ("non-negative",))


@pytest.fixture
def open_gate(monkeypatch):
    """Open one pocket readiness record inside this test only (the routes stay blocked)."""
    import app.cam.generator_readiness as readiness
    from app.cam.generator_readiness import GeneratorReadiness, GeneratorReadinessRecord

    def _open(key):
        permitting = dict(readiness.GENERATOR_READINESS)
        permitting[key] = GeneratorReadinessRecord(
            route=key, readiness=GeneratorReadiness.GOVERNED_BY_ASSET_AUTHORITY,
            reason="test only", exit_condition="test only")
        monkeypatch.setattr(readiness, "GENERATOR_READINESS", permitting)

    return _open


def test_gcode_still_answers_409_first(client):
    r = client.post("/api/cam/pocket/adaptive/gcode", json={**BODY, "feed_z": 300.0, "spindle_rpm": 12000.0, "margin": -1})
    assert r.status_code == 409, r.text


def test_gcode_behind_an_open_gate_refuses_with_422(client, open_gate):
    open_gate("adaptive_pocket_gcode")
    r = client.post("/api/cam/pocket/adaptive/gcode", json={**BODY, "feed_z": 300.0, "spindle_rpm": 12000.0, "margin": -1})
    _refused(r, ("non-negative",))


# --- only the planner's input checks become 422 -----------------------------

@pytest.mark.parametrize("exc, status", [
    pytest.param("PlannerInputError", 422, id="input-check-422"),
    # An unhandled error never reaches the request-id middleware; the sanctioned
    # marker steps around conftest's header guard so the status is what's asserted.
    pytest.param("ValueError", 500, id="other-valueerror-500", marks=pytest.mark.allow_missing_request_id),
    pytest.param("ZeroDivisionError", 500, id="other-error-500", marks=pytest.mark.allow_missing_request_id),
])
def test_only_planner_input_errors_become_422(client, monkeypatch, exc, status):
    from app.cam.planner_input_error import PlannerInputError

    errors = {"PlannerInputError": PlannerInputError, "ValueError": ValueError, "ZeroDivisionError": ZeroDivisionError}
    pr = importlib.import_module("app.routers.adaptive.plan_router")

    def boom(**_kw):
        raise errors[exc]("injected")

    monkeypatch.setattr(pr, "plan_adaptive_l2", boom)
    r = client.post("/api/cam/pocket/adaptive/plan", json=BODY)
    assert r.status_code == status, r.text


def test_planner_input_error_is_a_value_error():
    """Callers outside the adaptive routes that catch ValueError keep working."""
    from app.cam.planner_input_error import PlannerInputError

    assert issubclass(PlannerInputError, ValueError)


@pytest.mark.parametrize("module", ["cam/adaptive_core_l1.py", "cam/adaptive_core_l2.py", "cam/pocket_links.py"])
def test_planner_input_checks_raise_only_the_planner_type(module):
    """The class: every input check in the planner modules raises PlannerInputError."""
    tree = ast.parse((APP / module).read_text(encoding="utf-8"))
    raised = {
        n.exc.func.id
        for n in ast.walk(tree)
        if isinstance(n, ast.Raise) and isinstance(n.exc, ast.Call) and isinstance(n.exc.func, ast.Name)
    }
    assert raised == {"PlannerInputError"}, raised
