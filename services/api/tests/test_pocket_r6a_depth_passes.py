"""POCKET-R6a: pockets are cut in stepdown passes to exactly the requested depth.

Reproduced on main c2d1cb7a:
- plan() cut one pass at full depth whatever the stepdown (6 at 2 -> Z-6 once),
  and so did /cam/blueprint/to-adaptive and adaptive_kernel.plan_adaptive, which
  both accept a stepdown.
- intent-gcode and inlay looped, but on floats: 2.1 at 0.7 gave four passes,
  the third at -2.0999999999999996 and a repeat at -2.1 (handoff D1).

``pocket_links.depth_passes`` is the one rule: ceil(depth / stepdown - 1e-9)
passes, the last exactly at the requested depth. Every caller uses it.
"""
from __future__ import annotations

import io
import re

import pytest

from _pocket_cut_metrics import RECT_100x60
from app.cam.pocket_links import depth_passes

CASES = [  # (z_final, stepdown, expected passes)
    (-6.0, 2.0, [-2.0, -4.0, -6.0]),
    (-5.0, 2.0, [-2.0, -4.0, -5.0]),
    (-2.1, 0.7, [-0.7, -1.4, -2.1]),
    (-1.0, 2.0, [-1.0]),
]


def _depths(moves):
    """Cut depths in order of first use."""
    seen = []
    for m in moves:
        z = m.get("z")
        if z is not None and z < 0 and z not in seen:
            seen.append(z)
    return seen


def _approx(got, want):
    return len(got) == len(want) and all(g == pytest.approx(w, abs=1e-9) for g, w in zip(got, want))


@pytest.mark.parametrize("z_final, stepdown, want", CASES)
def test_depth_passes(z_final, stepdown, want):
    got = depth_passes(z_final, stepdown)
    assert _approx(got, want), got
    assert got[-1] == z_final, "the last pass lands exactly on the requested depth"


@pytest.mark.parametrize("z_final, stepdown", [(0.0, 2.0), (1.0, 2.0), (-2.0, 0.0), (-2.0, -1.0)])
def test_depth_passes_refuses_what_cannot_cut(z_final, stepdown):
    with pytest.raises(ValueError):
        depth_passes(z_final, stepdown)


def _plan(**kw):
    from app.routers.adaptive.plan_router import plan
    from app.schemas.adaptive_schemas import PlanIn

    body = {"loops": [{"pts": RECT_100x60}], "tool_d": 6.0, "stepover": 0.45, "margin": 0.5,
            "feed_xy": 1200.0, "safe_z": 5.0, **kw}
    return plan(PlanIn(**body))["moves"]


@pytest.mark.parametrize("z_final, stepdown, want", CASES)
def test_plan_cuts_each_pass(z_final, stepdown, want):
    assert _approx(_depths(_plan(z_rough=z_final, stepdown=stepdown)), want)


def test_plan_slowdown_is_identical_on_every_pass():
    moves = _plan(z_rough=-6.0, stepdown=2.0, slowdown_feed_pct=60.0)
    by_pass = {}
    z = None
    for m in moves:
        if m.get("code") == "G1" and "x" not in m and m.get("z") is not None:
            z = m["z"]
        elif m.get("code") == "G1" and "x" in m:
            by_pass.setdefault(z, []).append((m["f"], m.get("meta", {}).get("slowdown")))
    assert list(by_pass) == [-2.0, -4.0, -6.0]
    first = by_pass[-2.0]
    assert any(s is not None and s < 1.0 for _, s in first), "no slowdown at all: the check is vacuous"
    assert by_pass[-4.0] == first and by_pass[-6.0] == first


@pytest.mark.parametrize("z_final, stepdown, want", CASES)
def test_kernel_cuts_each_pass(z_final, stepdown, want):
    from app.services.adaptive_kernel import plan_adaptive

    out = plan_adaptive(loops=[RECT_100x60], tool_d=6.0, stepover=0.45, stepdown=stepdown, z_rough=z_final)
    assert _approx(_depths(out["moves"]), want)


def _dxf_rect() -> bytes:
    import ezdxf

    doc = ezdxf.new("R2000")
    doc.modelspace().add_lwpolyline(RECT_100x60, close=True, dxfattribs={"layer": "GEOMETRY"})
    s = io.StringIO()
    doc.write(s)
    return s.getvalue().encode()


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app)


@pytest.mark.parametrize("z_final, stepdown, want", CASES)
def test_blueprint_to_adaptive_cuts_each_pass(client, z_final, stepdown, want):
    r = client.post("/api/cam/blueprint/to-adaptive", params={"stepdown": stepdown, "z_rough": z_final},
                    files={"file": ("p.dxf", io.BytesIO(_dxf_rect()), "application/dxf")})
    assert r.status_code == 200, r.text
    assert _approx(_depths(r.json()["moves"]), want)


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


def _gcode_depths(text):
    plunges = re.findall(r"(?m)^G1 Z(-[\d.]+)", text)
    return [float(z) for z in dict.fromkeys(plunges)]


def test_intent_gcode_cuts_three_passes_for_2_1_at_0_7(client, open_gate):
    open_gate("pocketing_intent_gcode")
    pts = [{"x": x, "y": y} for x, y in RECT_100x60]
    body = {"mode": "router_3axis", "units": "mm", "context": {"stepdown_mm": 0.7, "spindle_rpm": 12000.0}, "options": {},
            "design": {"boundary": pts, "islands": [], "pocket_depth_mm": 2.1,
                       "tool_diameter_mm": 6.0, "stepover_percent": 45.0}}
    r = client.post("/api/cam/pocketing/intent-gcode", json=body)
    assert r.status_code == 200, r.text
    gcode = r.json()["gcode"]
    assert len(re.findall(r"\(--- Pass \d+", gcode)) == 3, gcode[:400]
    assert _approx(_gcode_depths(gcode), [-0.7, -1.4, -2.1])


def test_inlay_gcode_cuts_three_passes_for_2_1_at_0_7(client, open_gate):
    open_gate("inlay_pocket_gcode")
    r = client.post("/api/art-studio/inlay/export-gcode",
                    json={"fret_positions": [12], "double_at_12": False, "pocket_depth_mm": 2.1,
                          "stepdown_mm": 0.7, "tool_diameter_mm": 2.0, "marker_diameter_mm": 10.0})
    assert r.status_code == 200, r.text
    z = [float(v) for v in re.findall(r"(?m)^G1 Z(-[\d.]+)", r.text)]
    assert sorted(set(z), reverse=True) == pytest.approx([-0.7, -1.4, -2.1]), sorted(set(z))
    assert len(z) == 3, f"plunges {z}: one per pass for the single marker"
