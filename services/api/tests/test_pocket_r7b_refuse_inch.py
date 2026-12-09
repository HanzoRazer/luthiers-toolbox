"""POCKET-R7b: units other than millimetres are refused (handoff D4).

Reproduced: /plan with units="inch" returned 200 and the same moves as "mm".
Nothing converts inch to mm, so an inch drawing was cut 25.4x too small.
"""
from __future__ import annotations

import io

import pytest

from _pocket_cut_metrics import RECT_100x60

BODY = {"loops": [{"pts": RECT_100x60}], "tool_d": 6.0, "z_rough": -2.0, "stepdown": 2.0}


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app)


def _refused(r):
    assert r.status_code == 422, r.text
    detail = r.json()["detail"]
    assert detail["reason"] == "UNITS_NOT_SUPPORTED", detail
    assert "millimetres" in detail["message"], detail


@pytest.mark.parametrize("units", ["inch", "in", "MM", "cm"])
def test_plan_refuses_units_other_than_mm(client, units):
    _refused(client.post("/api/cam/pocket/adaptive/plan", json={**BODY, "units": units}))


def test_sim_refuses_inch(client):
    _refused(client.post("/api/cam/pocket/adaptive/sim", json={**BODY, "units": "inch"}))


def _dxf_rect() -> bytes:
    import ezdxf

    doc = ezdxf.new("R2000")
    doc.modelspace().add_lwpolyline(RECT_100x60, close=True, dxfattribs={"layer": "GEOMETRY"})
    s = io.StringIO()
    doc.write(s)
    return s.getvalue().encode()


def test_plan_from_dxf_refuses_inch(client):
    _refused(client.post("/api/cam/pocket/adaptive/plan_from_dxf", data={"tool_d": "6.0", "units": "inch"},
                         files={"file": ("p.dxf", io.BytesIO(_dxf_rect()), "application/dxf")}))


def test_mm_still_plans(client):
    r = client.post("/api/cam/pocket/adaptive/plan", json={**BODY, "units": "mm"})
    assert r.status_code == 200, r.text
    assert r.json()["moves"]


def test_mm_is_the_default(client):
    assert client.post("/api/cam/pocket/adaptive/plan", json=BODY).status_code == 200
