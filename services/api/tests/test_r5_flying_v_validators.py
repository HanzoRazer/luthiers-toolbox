"""
INV-037 R5-U — Flying V validators fail closed.

K7: a control-cavity depth at or beyond the stock (body) thickness is a BLOCK
(ok=False); the near-thickness WARN stays. XFER-037-06 (part): POST
/api/cam/guitar/flying_v/validate reports top-level ok = preflight ok AND depth ok.
The stock values below are lineage thicknesses recorded in INV-037; no spec value
is changed here.
"""

from __future__ import annotations

import dataclasses

import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)

CAVITY_35 = "G1 Z-35.0 F600"


def _spec_with_stock(thickness_mm):
    from app.cam.flying_v import load_flying_v_spec
    return dataclasses.replace(load_flying_v_spec(), body_thickness_mm=thickness_mm)


@pytest.mark.parametrize("stock_mm", [34.9, 31.75, 35.0])
def test_cavity_at_or_beyond_stock_is_block(stock_mm):
    from app.cam.flying_v import validate_control_cavity_depth
    res = validate_control_cavity_depth(CAVITY_35, spec=_spec_with_stock(stock_mm))
    assert res.ok is False
    assert any(e.startswith("BLOCK") and "break through" in e for e in res.errors)
    assert any("close to body thickness" in w for w in res.warnings)  # WARN kept


def test_cavity_within_stock_passes():
    from app.cam.flying_v import validate_control_cavity_depth
    res = validate_control_cavity_depth(CAVITY_35, spec=_spec_with_stock(44.45))
    assert res.ok is True
    assert res.errors == []


def test_near_thickness_is_warn_only():
    from app.cam.flying_v import validate_control_cavity_depth
    res = validate_control_cavity_depth(CAVITY_35, spec=_spec_with_stock(38.0))
    assert res.ok is True
    assert any("close to body thickness" in w for w in res.warnings)


def test_validate_route_ok_false_when_preflight_fails():
    gcode = client.post("/api/cam/guitar/flying_v/toolpath/control_cavity").json()["gcode"]
    j = client.post("/api/cam/guitar/flying_v/validate",
                    json={"gcode": gcode, "operation": "control_cavity", "use_preflight": True}).json()
    assert j["preflight_ok"] is False
    assert j["errors"] == []          # depth check alone passes
    assert j["ok"] is False           # aggregate: preflight ok AND depth ok


def test_validate_route_ok_when_both_pass():
    gcode = "G21\nG90\nM3 S18000\nG0 Z5.0\nG1 Z-35.0 F600\nG1 X10 Y10 F2000\nG0 Z5.0\nM5\nM30\n"
    j = client.post("/api/cam/guitar/flying_v/validate",
                    json={"gcode": gcode, "operation": "control_cavity", "use_preflight": True}).json()
    assert j["preflight_ok"] is True, j["preflight_errors"]
    assert j["ok"] is True


def test_validate_route_fails_closed_when_preflight_unavailable(monkeypatch):
    import app.cam.preflight_gate as pg

    def boom(*a, **k):
        raise RuntimeError("preflight down")

    monkeypatch.setattr(pg, "preflight_validate", boom)
    j = client.post("/api/cam/guitar/flying_v/validate",
                    json={"gcode": CAVITY_35, "operation": "control_cavity", "use_preflight": True}).json()
    assert j["preflight_ok"] is None
    assert j["ok"] is False


def test_validate_route_without_preflight_is_depth_only():
    j = client.post("/api/cam/guitar/flying_v/validate",
                    json={"gcode": CAVITY_35, "operation": "control_cavity", "use_preflight": False}).json()
    assert j["preflight_ok"] is None
    assert j["ok"] is True
