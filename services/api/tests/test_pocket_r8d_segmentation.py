"""POCKET-R8d: POST /api/vision/photo-to-gcode builds its program with build_program.

Reproduced on main 2fc9b089 (gate opened inside the run, segmentation stubbed to
a 100 x 60 mm rectangle, 9 mm asked at 3 mm per pass): the route hand-built its
program with no spindle-on line (1,372 cuts with the spindle off), handed the
planner z_rough=-stepdown (one pass to -3; -6 and -9 never cut) and the planner's
default plunge feed (300), and used post_processor only in the file name.

Now final depth and plunge feed are required, the post's header turns the
spindle on, and an unknown post is 422 before the image is sent anywhere.
"""
from __future__ import annotations

import io
import re

import pytest

from _gcode_judge import judge_pocket

ROUTE = "/api/vision/photo-to-gcode"
RECT = [(0.0, 0.0), (100.0, 0.0), (100.0, 60.0), (0.0, 60.0)]
ASK = dict(tool_diameter_mm=6, stepover=0.45, stepdown_mm=3, feed_rate_mm_min=500,
           post_processor="LinuxCNC", final_depth_mm=9, plunge_feed_mm_min=100,
           spindle_rpm=12000)  # POCKET-R9b (D26): required
SPINDLE_ON = re.compile(r"^\s*M0*[34]\b", re.I)
PROGRAM_END = re.compile(r"^\s*M0*(2|30)\b", re.I)


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app)


@pytest.fixture
def route(client, monkeypatch):
    """Open this route's readiness record inside the test only; stub the vision
    service to a 100 x 60 mm rectangle; capture what the route writes to CAS."""
    import app.cam.generator_readiness as readiness
    import app.vision.segmentation_router as sr
    from app.cam.generator_readiness import GeneratorReadiness, GeneratorReadinessRecord
    from app.vision.segmentation_service import SegmentationResult

    key = "vision_photo_to_gcode"
    permitting = dict(readiness.GENERATOR_READINESS)
    permitting[key] = GeneratorReadinessRecord(
        route=key, readiness=GeneratorReadiness.GOVERNED_BY_ASSET_AUTHORITY, reason="test only", exit_condition="test only")
    monkeypatch.setattr(readiness, "GENERATOR_READINESS", permitting)

    seen = {"segment": 0, "files": {}}
    result = SegmentationResult(polygon_normalized=[], polygon_mm=RECT, confidence=0.9, guitar_type="test",
                                image_width=1, image_height=1, target_width_mm=100, target_height_mm=60, point_count=4)

    class _Service:
        def __init__(self, client):
            pass

        def segment(self, **kwargs):
            seen["segment"] += 1
            return result

        def export_to_dxf(self, r):
            return b"0\nEOF\n"

        def export_to_svg(self, r):
            return "<svg/>"

    real_put = sr.put_bytes_attachment

    def _put(data, **kw):
        seen["files"][kw.get("filename", "")] = data
        return real_put(data, **kw)

    monkeypatch.setattr(sr, "get_vision_client", lambda name: object())
    monkeypatch.setattr(sr, "GuitarSegmentationService", _Service)
    monkeypatch.setattr(sr, "put_bytes_attachment", _put)

    def _post(**form):
        data = {k: str(v) for k, v in dict(ASK, **form).items() if v is not None}
        r = client.post(ROUTE, data=data, files={"file": ("p.png", io.BytesIO(b"\x89PNG\r\n"), "image/png")})
        programs = [v.decode() for k, v in seen["files"].items() if k.endswith(".nc")]
        return r, (programs[0] if programs else None)

    _post.seen = seen
    return _post


def _cut_depths(text):
    return sorted({round(float(w[1:]), 3) for line in text.splitlines() if line.startswith(("G1", "G01"))
                   for w in line.split() if w.startswith("Z") and float(w[1:]) < 0})


def test_depth_9_at_3_per_pass_cuts_three_passes_with_the_spindle_on(route):
    r, text = route()
    assert r.status_code == 200 and r.json()["ok"] is True, r.text
    assert _cut_depths(text) == [-9.0, -6.0, -3.0]
    lines = text.splitlines()
    first_cut = next(i for i, l in enumerate(lines) if re.search(r"\bZ-", l))
    assert any(SPINDLE_ON.match(l) for l in lines[:first_cut]), "spindle must be on before the first move below Z0"
    assert sum(1 for l in lines if re.match(r"^\s*G2[01]\b", l)) == 1  # one unit code
    assert [l for l in lines if PROGRAM_END.match(l)] == [lines[-1]]  # one program end, last


def test_the_finished_program_passes_the_judge(route):
    """LinuxCNC has no known feed fault (rows 31, 52 are GRBL/Mach4/PathPilot/MASSO feeds)."""
    r, text = route()
    assert r.status_code == 200, r.text
    assert judge_pocket(text, boundary=RECT, tool_d=6, margin=0.5, z_final=-9, stepdown=3,
                        feed_xy=500, feed_z=100, dialect="", min_feed_ratio=0.6) == []


def test_the_post_header_is_the_one_asked_for(route):
    _, text = route(post_processor="Mach4")
    assert "(Mach4 CNC Controller)" in text and "(POST=Mach4;" in text


@pytest.mark.parametrize("missing", ["final_depth_mm", "plunge_feed_mm_min", "spindle_rpm"])  # spindle: POCKET-R9b
def test_final_depth_and_plunge_feed_are_required(route, missing):
    r, text = route(**{missing: None})
    assert r.status_code == 422, r.text
    assert text is None and route.seen["segment"] == 0


def test_an_unknown_post_is_422_before_the_image_is_segmented(route):
    r, text = route(post_processor="NoSuchPost")
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["reason"] == "UNKNOWN_POST"
    assert route.seen["segment"] == 0 and text is None


def test_guard_a_refused_planner_input_stays_422(route):
    """Guard, passes on main too: plan() answers PlannerInputError with 422
    (POCKET-R7e); the route must not turn it into 200 ok=false."""
    r, text = route(feed_rate_mm_min=0)  # plan() passes it; the planner core refuses it (PlannerInputError)
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["reason"] == "PLANNER_INPUT_OUT_OF_RANGE"
    assert text is None
