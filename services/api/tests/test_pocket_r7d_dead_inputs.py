"""POCKET-R7d: planner inputs that changed nothing are removed (handoff step 7d).

Reproduced before removal, on rectangle, island, L and triangle pockets:
``smoothing`` 0.05 / 0.5 / 1.0 and ``target_stepover`` 0.3 / 0.7 gave the same
moves. The offsetter uses min(arc_tolerance_mm, OFFSET_ARC_TOL_MM), so
``smoothing`` never reached the geometry, and ``target_stepover`` had only a
range check left after POCKET-R2a. ``adopt_overrides`` was read by nothing.

A caller sending them now gets 422 extra_forbidden (POCKET-R7a), so a value
that does nothing can no longer look as if it was applied.
"""
from __future__ import annotations

import inspect

import pytest

from _pocket_cut_metrics import RECT_100x60

BODY = {"loops": [{"pts": RECT_100x60}], "tool_d": 6.0, "z_rough": -4.0, "stepdown": 2.0}
DEAD = {"smoothing": 0.8, "target_stepover": 0.45, "adopt_overrides": True}


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app)


def _unknown(r, name):
    assert r.status_code == 422, r.text
    hits = [e for e in r.json()["detail"] if e.get("loc", [None])[-1] == name]
    assert hits and hits[0]["type"] == "extra_forbidden", r.text


@pytest.mark.parametrize("name", sorted(DEAD))
def test_plan_refuses_a_removed_input(client, name):
    _unknown(client.post("/api/cam/pocket/adaptive/plan", json={**BODY, name: DEAD[name]}), name)


@pytest.mark.parametrize("name", sorted(DEAD))
def test_gcode_refuses_a_removed_input_before_the_gate(client, name):
    body = {**BODY, "feed_z": 300.0, name: DEAD[name]}
    _unknown(client.post("/api/cam/pocket/adaptive/gcode", json=body), name)


def test_plan_without_them_still_plans(client):
    r = client.post("/api/cam/pocket/adaptive/plan", json=BODY)
    assert r.status_code == 200, r.text
    assert r.json()["moves"]


def test_planner_signatures_no_longer_take_them():
    from app.cam.adaptive_core_l2 import adaptive_local_stepover, plan_adaptive_l2

    assert not {"smoothing_radius", "target_stepover"} & set(inspect.signature(plan_adaptive_l2).parameters)
    assert "target_stepover" not in inspect.signature(adaptive_local_stepover).parameters


def test_dxf_plan_route_no_longer_advertises_them(client):
    spec = client.get("/openapi.json").json()
    op = spec["paths"]["/api/cam/pocket/adaptive/plan_from_dxf"]["post"]
    ref = op["requestBody"]["content"]["multipart/form-data"]["schema"]["$ref"].rsplit("/", 1)[-1]
    fields = set(spec["components"]["schemas"][ref]["properties"])
    assert "feed_xy" in fields  # control: the form is the one we think it is
    assert not {"smoothing", "target_stepover"} & fields


def test_project_overrides_cannot_name_them():
    from app.cam.project_adapter import ALLOWED_MACHINING_OVERRIDES

    assert not set(DEAD) & ALLOWED_MACHINING_OVERRIDES


def test_feasibility_evaluates_a_plan_request_without_smoothing():
    """The feasibility dispatch no longer requires a field the plan request lacks."""
    from app.rmos.api.rmos_feasibility_router import compute_adaptive_feasibility
    from app.schemas.adaptive_schemas import PlanIn

    req = PlanIn(**BODY).model_dump()
    assert "smoothing" not in req
    out = compute_adaptive_feasibility(req=req)
    assert "adaptive plan parameters absent" not in str(out), out
    assert out["safety"]["details"]["derived_inputs"]["smoothing"].startswith("removed"), out
