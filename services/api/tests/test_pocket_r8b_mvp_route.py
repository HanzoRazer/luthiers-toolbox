"""POCKET-R8b: the DXF-to-GRBL route cuts what was asked and says what it decided.

Reproduced on /api/rmos/wrap/mvp/dxf-to-grbl (gate opened inside the test):
- it read each move's "cmd" (the planner writes "code"): every rapid and arc
  was emitted as G1, and the judge found feed moves with no feed rate;
- margin never reached the planner;
- the decision was a constant GREEN: a plan firing F011 (YELLOW) said GREEN;
- post_id did not exist (Mach4 changed nothing; an unknown post was 200);
- the program ended with G0 X0 Y0;
- any ValueError/TypeError/KeyError/... came back 200 ok:false (open item 30).
"""
from __future__ import annotations

import importlib
import io
import re

import pytest

from _gcode_judge import read_program

ROUTE = "/api/rmos/wrap/mvp/dxf-to-grbl"
RECT = [(0, 0), (100, 0), (100, 60), (0, 60)]
ASK = {"tool_d": 6, "z_rough": -6, "stepdown": 2, "feed_xy": 500, "feed_z": 100, "margin": 2,
       "spindle_rpm": 12000}  # POCKET-R9b (D26): required, no default


def _dxf() -> bytes:
    import ezdxf

    doc = ezdxf.new("R2000")
    doc.header["$INSUNITS"] = 4  # mm; ezdxf.new() writes 6 (metres), which POCKET-R8c honours
    doc.modelspace().add_lwpolyline(RECT, close=True)
    s = io.StringIO()
    doc.write(s)
    return s.getvalue().encode()


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app)


@pytest.fixture
def post(client, monkeypatch):
    """POST to the route with its readiness record opened inside this test only."""
    import app.cam.generator_readiness as readiness
    from app.cam.generator_readiness import GeneratorReadiness, GeneratorReadinessRecord

    key = "rmos_mvp_dxf_to_grbl"
    permitting = dict(readiness.GENERATOR_READINESS)
    permitting[key] = GeneratorReadinessRecord(
        route=key, readiness=GeneratorReadiness.GOVERNED_BY_ASSET_AUTHORITY, reason="test only", exit_condition="test only")
    monkeypatch.setattr(readiness, "GENERATOR_READINESS", permitting)

    def _post(c=client, **form):
        return c.post(ROUTE, data={k: str(v) for k, v in form.items()},
                      files={"file": ("p.dxf", io.BytesIO(_dxf()), "application/dxf")})

    return _post


def _text(r) -> str:
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["ok"] is True, j
    return j["gcode"]["text"]


def _cuts(text):
    return [l for l in text.splitlines() if l.startswith("G1") and ("X" in l or "Y" in l)]


def test_program_is_well_formed_and_ends_without_a_return_to_origin(post):
    t = _text(post(**ASK))
    lines = t.splitlines()
    assert read_program(t).faults == []
    assert "G0 X0 Y0" not in t
    assert [l for l in lines if re.match(r"^\s*M0*(2|30)(?!\d)", l)] == [lines[-1]]
    assert any(l.startswith("G0 ") for l in lines), "rapids must stay rapids"


def test_asked_depth_and_cut_feed_reach_the_program(post):
    t = _text(post(**ASK))
    zs = [float(z) for z in re.findall(r"Z(-?\d+\.?\d*)", t)]
    assert min(zs) == -6.0
    feeds = [float(f) for l in _cuts(t) for f in re.findall(r"F(\d+\.?\d*)", l)]
    assert max(feeds) == 500.0, sorted(set(feeds))


def test_margin_reaches_the_planner(post):
    t = _text(post(**ASK))
    xs = [float(x) for l in _cuts(t) for x in re.findall(r"X(-?\d+\.?\d*)", l)]
    assert min(xs) >= 2 + 3 - 0.01, min(xs)  # margin + tool radius from the wall at X0


def test_plunge_feed_is_exact_on_mach4(post):
    t = _text(post(**ASK, post_id="Mach4"))
    plunges = {float(f) for l in t.splitlines() if l.startswith("G1 Z") for f in re.findall(r"F(\d+\.?\d*)", l)}
    assert plunges == {100.0}


def test_plunge_feed_is_exact_on_grbl(post):
    """Open item 31, closed by POCKET-R9a (was a strict xfail: GRBL floored F100 to F120)."""
    t = _text(post(**ASK))
    plunges = {float(f) for l in t.splitlines() if l.startswith("G1 Z") for f in re.findall(r"F(\d+\.?\d*)", l)}
    assert plunges == {100.0}


def test_reports_the_computed_decision(post):
    j = post(tool_d=6, z_rough=-3, stepdown=1.5, feed_xy=500, feed_z=2000, spindle_rpm=12000).json()
    assert j["decision"]["risk_level"] == "YELLOW", j["decision"]
    assert "F011" in j["feasibility"]["rules_triggered"]


def test_red_feasibility_emits_no_program(post):
    r = post(tool_d=6, z_rough=1, stepdown=1.5, spindle_rpm=12000)  # F004: z_rough must be negative
    assert r.status_code == 409, r.text
    assert "gcode" not in r.text or r.json().get("gcode") is None


def test_post_id_changes_the_header(post):
    grbl = _text(post(**ASK)).splitlines()[:3]
    mach4 = _text(post(**ASK, post_id="Mach4")).splitlines()[:3]
    assert grbl != mach4 and "(Mach4 CNC Controller)" in mach4


def test_unknown_post_is_422(post):
    r = post(**ASK, post_id="NoSuchPost")
    assert r.status_code == 422, r.text
    assert "NoSuchPost" in r.json()["detail"]["message"]


def test_spindle_rpm_0_is_refused_by_validation(post):
    """POCKET-R9b (D26): there is no dry run any more (0 used to drop the spindle line)."""
    r = post(**{**ASK, "spindle_rpm": 0})
    assert r.status_code == 422, r.text
    assert any(e["loc"][-1] == "spindle_rpm" for e in r.json()["detail"]), r.text


def test_spindle_dwell_reaches_the_program(post):
    t = _text(post(**ASK, spindle_dwell_ms=500))
    assert "G4 P0.5" in t.splitlines()


def test_smoothing_is_no_longer_an_input(client):
    spec = client.get("/openapi.json").json()
    ref = spec["paths"][ROUTE]["post"]["requestBody"]["content"]["multipart/form-data"]["schema"]["$ref"].rsplit("/", 1)[-1]
    fields = set(spec["components"]["schemas"][ref]["properties"])
    assert "feed_z" in fields and "post_id" in fields
    assert "smoothing" not in fields


@pytest.mark.allow_missing_request_id  # an unhandled error never reaches the request-id middleware
def test_a_plain_value_error_is_500_not_ok_false(post, monkeypatch):
    from fastapi.testclient import TestClient

    from app.main import app

    pr = importlib.import_module("app.routers.adaptive.plan_router")

    def boom(_body):
        raise ValueError("injected defect")

    monkeypatch.setattr(pr, "plan", boom)
    r = post(c=TestClient(app, raise_server_exceptions=False), **ASK)
    assert r.status_code == 500, r.text


def test_route_still_answers_409_first(client):
    r = client.post(ROUTE, data={"tool_d": "6", "spindle_rpm": "12000"}, files={"file": ("p.dxf", io.BytesIO(_dxf()), "application/dxf")})
    assert r.status_code == 409, r.text
