"""POCKET-R6b: plunges run at the plunge feed, cuts at the XY feed (handoff D2).

Reproduced on main: to_toolpath wrote every plunge at feed_xy. /plan had no
plunge feed at all, and the kernel, blueprint, intent and inlay callers took
one (feed_z / plunge_rate) and dropped it. The M.4 session override scaled
plunges with the cuts, and the time estimate assumed a fixed 300 mm/min.

Now to_toolpath takes feed_z with no default; PlanIn.feed_z defaults to 300
(> 0); GcodeIn requires it.
"""
from __future__ import annotations

import io
import re

import pytest

from _pocket_cut_metrics import RECT_100x60

FEED_XY = 1200.0
FEED_Z = 137.0  # matches no default and no slowdown floor


def _plunges(moves):
    return [m for m in moves if m.get("code") == "G1" and m.get("z") is not None and m["z"] < 0 and "x" not in m]


def _cuts(moves):
    return [m for m in moves if m.get("code") == "G1" and "x" in m]


def _assert_feeds(moves, feed_z=FEED_Z):
    plunges, cuts = _plunges(moves), _cuts(moves)
    assert plunges and cuts, "no plunges or no cuts: the check is vacuous"
    assert {m["f"] for m in plunges} == {feed_z}, {m["f"] for m in plunges}
    assert all(m["f"] != feed_z for m in cuts), "a cut ran at the plunge feed"


def _plan(**kw):
    from app.routers.adaptive.plan_router import plan
    from app.schemas.adaptive_schemas import PlanIn

    body = {"loops": [{"pts": RECT_100x60}], "tool_d": 6.0, "stepover": 0.45, "margin": 0.5,
            "feed_xy": FEED_XY, "safe_z": 5.0, "z_rough": -4.0, "stepdown": 2.0, **kw}
    return plan(PlanIn(**body))


def test_to_toolpath_requires_feed_z():
    from app.cam.adaptive_core_l1 import to_toolpath

    with pytest.raises(TypeError):
        to_toolpath([(0, 0), (10, 0)], FEED_XY, -1.0, 5.0)  # type: ignore[call-arg]


@pytest.mark.parametrize("bad", [0.0, -5.0])
def test_to_toolpath_refuses_a_feed_z_that_cannot_move(bad):
    from app.cam.adaptive_core_l1 import to_toolpath

    with pytest.raises(ValueError):
        to_toolpath([(0, 0), (10, 0)], FEED_XY, -1.0, 5.0, feed_z=bad)


def test_plan_plunges_at_feed_z_and_cuts_never():
    _assert_feeds(_plan(feed_z=FEED_Z)["moves"])


def test_plan_feed_z_defaults_to_300():
    _assert_feeds(_plan()["moves"], feed_z=300.0)


@pytest.mark.parametrize("bad", [0.0, -1.0])
def test_plan_refuses_a_feed_z_that_cannot_move(bad):
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        _plan(feed_z=bad)


def test_session_override_leaves_plunges_alone():
    # 1.5 is outside the Live Learn clamp since POCKET-R9a; raising a cut needs the opt-in since POCKET-R9b (row 118)
    moves = _plan(feed_z=FEED_Z, session_override_factor=1.25, session_override_may_raise=True)["moves"]
    assert {m["f"] for m in _plunges(moves)} == {FEED_Z}
    base = [m["f"] for m in _cuts(_plan(feed_z=FEED_Z)["moves"])]
    scaled = [m["f"] for m in _cuts(moves)]
    assert scaled == [pytest.approx(f * 1.25) for f in base], "the override still scales the cuts"


def test_plan_time_estimate_uses_feed_z():
    slow = _plan(feed_z=50.0)["stats"]["time_s"]
    fast = _plan(feed_z=1000.0)["stats"]["time_s"]
    assert slow > fast


def test_kernel_plunges_at_feed_z():
    from app.services.adaptive_kernel import plan_adaptive

    out = plan_adaptive(loops=[RECT_100x60], tool_d=6.0, stepover=0.45, stepdown=2.0, z_rough=-4.0,
                        feed_xy=FEED_XY, feed_z=FEED_Z)
    _assert_feeds(out["moves"])


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app)


def _dxf_rect() -> bytes:
    import ezdxf

    doc = ezdxf.new("R2000")
    doc.modelspace().add_lwpolyline(RECT_100x60, close=True, dxfattribs={"layer": "GEOMETRY"})
    s = io.StringIO()
    doc.write(s)
    return s.getvalue().encode()


def test_blueprint_to_adaptive_plunges_at_feed_z(client):
    r = client.post("/api/cam/blueprint/to-adaptive",
                    params={"stepdown": 2.0, "z_rough": -4.0, "feed_xy": FEED_XY, "feed_z": FEED_Z},
                    files={"file": ("p.dxf", io.BytesIO(_dxf_rect()), "application/dxf")})
    assert r.status_code == 200, r.text
    _assert_feeds(r.json()["moves"])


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


def _gcode_feeds(text):
    plunge = [float(f) for f in re.findall(r"(?m)^G1 Z-[\d.]+ F([\d.]+)", text)]
    cut = [float(f) for f in re.findall(r"(?m)^G1 X[-\d.]+ Y[-\d.]+ F([\d.]+)", text)]
    assert plunge and cut, "no plunges or no cuts: the check is vacuous"
    return set(plunge), set(cut)


def test_intent_gcode_plunges_at_the_plunge_rate(client, open_gate):
    open_gate("pocketing_intent_gcode")
    pts = [{"x": x, "y": y} for x, y in RECT_100x60]
    body = {"mode": "router_3axis", "units": "mm",
            "context": {"stepdown_mm": 2.0, "plunge_rate_mm_min": FEED_Z, "feed_rate_mm_min": FEED_XY, "spindle_rpm": 12000.0},
            "options": {},
            "design": {"boundary": pts, "islands": [], "pocket_depth_mm": 4.0,
                       "tool_diameter_mm": 6.0, "stepover_percent": 45.0}}
    r = client.post("/api/cam/pocketing/intent-gcode", json=body)
    assert r.status_code == 200, r.text
    plunge, cut = _gcode_feeds(r.json()["gcode"])
    assert plunge == {FEED_Z} and FEED_Z not in cut, (plunge, cut)


def test_inlay_gcode_plunges_at_the_plunge_rate(client, open_gate):
    open_gate("inlay_pocket_gcode")
    r = client.post("/api/art-studio/inlay/export-gcode",
                    json={"fret_positions": [12], "double_at_12": False, "pocket_depth_mm": 2.0,
                          "stepdown_mm": 1.0, "tool_diameter_mm": 2.0, "marker_diameter_mm": 10.0,
                          "feed_rate_mm_min": FEED_XY, "plunge_rate_mm_min": FEED_Z})
    assert r.status_code == 200, r.text
    plunge, cut = _gcode_feeds(r.text)
    assert plunge == {FEED_Z} and FEED_Z not in cut, (plunge, cut)


GCODE_BODY = {"loops": [{"pts": RECT_100x60}], "tool_d": 6.0, "feed_xy": FEED_XY, "z_rough": -4.0, "stepdown": 2.0}


def test_gcode_request_without_feed_z_is_refused_by_validation(client):
    r = client.post("/api/cam/pocket/adaptive/gcode", json=GCODE_BODY)
    assert r.status_code == 422, r.text
    assert any(e.get("loc", [None])[-1] == "feed_z" for e in r.json()["detail"]), r.text


def test_gcode_request_with_feed_z_still_reaches_the_readiness_gate(client):
    r = client.post("/api/cam/pocket/adaptive/gcode", json={**GCODE_BODY, "feed_z": FEED_Z, "spindle_rpm": 12000.0})
    assert r.status_code == 409, r.text


def test_plan_from_dxf_plunges_at_feed_z_and_echoes_it(client):
    r = client.post("/api/cam/pocket/adaptive/plan_from_dxf",
                    data={"tool_d": "6.0", "stepdown": "2.0", "z_rough": "-4.0", "feed_xy": str(FEED_XY),
                          "feed_z": str(FEED_Z)},
                    files={"file": ("p.dxf", io.BytesIO(_dxf_rect()), "application/dxf")})
    assert r.status_code == 200, r.text
    out = r.json()
    _assert_feeds(out["plan"]["moves"])
    assert out["request"]["feed_z"] == FEED_Z, "the echoed request must carry feed_z for /gcode"


def test_plan_from_dxf_refuses_a_feed_z_that_cannot_move(client):
    r = client.post("/api/cam/pocket/adaptive/plan_from_dxf",
                    data={"tool_d": "6.0", "feed_z": "0"},
                    files={"file": ("p.dxf", io.BytesIO(_dxf_rect()), "application/dxf")})
    assert r.status_code == 422, r.text
