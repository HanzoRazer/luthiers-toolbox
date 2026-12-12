"""POCKET-R7a: an unknown planner input is refused, never silently dropped (P-04).

Reproduced on main: PlanIn ignored names it did not know, so
/rmos/wrap/mvp/dxf-to-grbl's z_final, feed, plunge and rapid never reached the
planner: it cut at the defaults whatever the user sent.
"""
from __future__ import annotations

import io

import pytest

from _pocket_cut_metrics import RECT_100x60

BODY = {"loops": [{"pts": RECT_100x60}], "tool_d": 6.0, "z_rough": -4.0, "stepdown": 2.0}


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app)


def _unknown(r, name):
    assert r.status_code == 422, r.text
    hits = [e for e in r.json()["detail"] if e.get("loc", [None])[-1] == name]
    assert hits and hits[0]["type"] == "extra_forbidden", r.text


@pytest.mark.parametrize("name", ["z_final", "feed", "plunge", "rapid", "stepover_pct"])
def test_plan_refuses_an_unknown_name(client, name):
    _unknown(client.post("/api/cam/pocket/adaptive/plan", json={**BODY, name: 1.0}), name)


def test_gcode_refuses_an_unknown_name_before_the_gate(client):
    _unknown(client.post("/api/cam/pocket/adaptive/gcode", json={**BODY, "feed_z": 300.0, "plunge": 100.0}), "plunge")


def test_plan_still_accepts_every_known_name(client):
    r = client.post("/api/cam/pocket/adaptive/plan", json={**BODY, "feed_xy": 900.0, "feed_z": 200.0, "safe_z": 5.0})
    assert r.status_code == 200, r.text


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


def _dxf_rect() -> bytes:
    import ezdxf

    doc = ezdxf.new("R2000")
    doc.header["$INSUNITS"] = 4  # mm; ezdxf.new() writes 6 (metres), which POCKET-R8c honours
    doc.modelspace().add_lwpolyline(RECT_100x60, close=True, dxfattribs={"layer": "0"})
    s = io.StringIO()
    doc.write(s)
    return s.getvalue().encode()


def test_mvp_dxf_route_passes_its_inputs_to_the_planner(client, open_gate, monkeypatch):
    import importlib

    open_gate("rmos_mvp_dxf_to_grbl")
    plan_module = importlib.import_module("app.routers.adaptive.plan_router")
    real_plan = plan_module.plan
    seen = {}

    def spy(body):
        seen["body"] = body
        return real_plan(body)

    monkeypatch.setattr(plan_module, "plan", spy)
    client.post("/api/rmos/wrap/mvp/dxf-to-grbl",
                data={"tool_d": "6.0", "z_rough": "-4.5", "feed_xy": "777", "feed_z": "123", "rapid": "2500",
                      "spindle_rpm": "12000"},  # POCKET-R9b (D26): required
                files={"file": ("p.dxf", io.BytesIO(_dxf_rect()), "application/dxf")})
    body = seen.get("body")
    assert body is not None, "the planner was never reached"
    assert (body.z_rough, body.feed_xy, body.feed_z, body.machine_rapid) == (-4.5, 777.0, 123.0, 2500.0)
