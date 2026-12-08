"""POCKET-R5: trochoids are refused, not emitted.

``trochoid_l3.insert_trochoids`` (its only live caller is ``plan()``) builds
each loop about a centre one step ahead and one trochoid radius to the left.
On a 30 mm segment with radius 1.5 and pitch 3 (witness below):

* every G3 starts about 4.04 mm from its centre and ends 1.68 mm from it:
  not an arc. GRBL rejects the block (arc radius error); other controllers
  cut something undefined;
* the G2 arcs run at 3.35-4.04 mm, not the requested 1.5 mm;
* the loops run past the segment end (x = 33.75 on a 30 mm segment).

Owner decision (2026-12-08): refuse with a 422.
"""
from __future__ import annotations

import math

import pytest
from fastapi import HTTPException

from _pocket_cut_metrics import RECT_100x60
from app.cam.trochoid_l3 import insert_trochoids


def test_witness_trochoid_output_is_not_valid_motion():
    """Why trochoids are refused (passes with or without the refusal)."""
    moves = [{"code": "G0", "x": 0.0, "y": 0.0},
             {"code": "G1", "x": 30.0, "y": 0.0, "f": 1200.0, "meta": {"slowdown": 0.5}}]
    out = insert_trochoids(moves, 1.5, 3.0, 0.0)
    g3_mismatch, g2_radii, pos = [], [], (0.0, 0.0)
    for m in out:
        if m["code"] in ("G2", "G3"):
            c = (pos[0] + m["i"], pos[1] + m["j"])
            r0, r1 = math.dist(pos, c), math.dist((m["x"], m["y"]), c)
            (g3_mismatch.append(abs(r0 - r1)) if m["code"] == "G3" else g2_radii.append(r0))
        if "x" in m:
            pos = (m["x"], m["y"])
    assert g3_mismatch and min(g3_mismatch) > 1.0, "every G3 has start and end radii more than 1 mm apart"
    assert min(g2_radii) > 3.0, "G2 radius is not the requested 1.5 mm"
    assert max(m["x"] for m in out if "x" in m) > 30.0 + 3.0, "loops run past the segment end"


def _body(**kw):
    from app.schemas.adaptive_schemas import PlanIn

    base = {"loops": [{"pts": RECT_100x60}], "tool_d": 6.0, "stepover": 0.45, "stepdown": 2.0,
            "z_rough": -2.0, "feed_xy": 1200.0, "safe_z": 5.0}
    base.update(kw)
    return PlanIn(**base)


def test_plan_refuses_trochoids_with_422():
    from app.routers.adaptive.plan_router import plan
    from app.routers.adaptive.trochoid_refusal import TROCHOIDS_NOT_SUPPORTED

    with pytest.raises(HTTPException) as exc:
        plan(_body(use_trochoids=True))
    assert exc.value.status_code == 422
    assert exc.value.detail["reason"] == TROCHOIDS_NOT_SUPPORTED


def test_plan_without_trochoids_emits_no_arcs():
    from app.routers.adaptive.plan_router import plan

    out = plan(_body())
    assert not [m for m in out["moves"] if m.get("code") in ("G2", "G3")]
    assert out["stats"]["trochoid_arcs"] == 0


def test_plan_route_returns_422_for_trochoids():
    from fastapi.testclient import TestClient
    from app.main import app

    body = _body(use_trochoids=True).model_dump(mode="json")
    r = TestClient(app).post("/api/cam/pocket/adaptive/plan", json=body)
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["reason"] == "TROCHOIDS_NOT_SUPPORTED"
