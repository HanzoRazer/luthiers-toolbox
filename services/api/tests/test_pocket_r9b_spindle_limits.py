"""POCKET-R9b: spindle speed (D26), machine limits (D27), open items 114, 117, 118.

Handoff HANDOFF_POCKET_STEPS_9a-13_2026-12-11.md, step 9b, with Ross's rulings
of 2026-12-11:

* every program build_program writes has exactly one ``M3 S<rpm>``, after the
  first move to safe Z and before the first cut; the post headers carry none
  (row 114's header part); ``spindle_rpm`` is required on every G-code request,
  and the intent-gcode route is brought in;
* a ``machine_profile_id`` that is given must exist (else 422); its feed,
  travel and spindle limits are checked, naming each limit; none given, no check;
* row 118: a learned Live Learn factor may slow a cut, and raises one above the
  request only when the request opts in (``session_override_may_raise``);
* row 117: ``inline_min_f`` is gone from the post profiles and refused on requests.

Each test fails on main 6434f924 except the ones named ``test_guard_*``.
The routes stay BLOCKED; their readiness records are opened inside a test only.
"""
from __future__ import annotations

import io
import json
import re
import zipfile
from pathlib import Path

import pytest

from _pocket_cut_metrics import RECT_100x60
from test_pocket_r8d_segmentation import route  # noqa: F401  (photo-to-gcode fixture, vision stubbed)

GCODE = "/api/cam/pocket/adaptive/gcode"
BATCH = "/api/cam/pocket/adaptive/batch_export"
MVP = "/api/rmos/wrap/mvp/dxf-to-grbl"
INTENT = "/api/cam/pocketing/intent-gcode"
POSTS = ["GRBL", "Mach4", "LinuxCNC", "PathPilot", "MASSO"]
PROFILE = "GRBL_3018_Default"  # limits.feed_xy 1200, axes.travel_mm [300, 180, 45], spindle.max_rpm 12000
PROFILES_JSON = Path(__file__).resolve().parents[1] / "app" / "assets" / "post_profiles.json"
F = re.compile(r"F(\d+\.?\d*)")


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app)


@pytest.fixture
def open_gate(monkeypatch):
    import app.cam.generator_readiness as readiness
    from app.cam.generator_readiness import GeneratorReadiness, GeneratorReadinessRecord

    def _open(*keys):
        permitting = dict(readiness.GENERATOR_READINESS)
        for key in keys:
            permitting[key] = GeneratorReadinessRecord(
                route=key, readiness=GeneratorReadiness.GOVERNED_BY_ASSET_AUTHORITY,
                reason="test only", exit_condition="test only")
        monkeypatch.setattr(readiness, "GENERATOR_READINESS", permitting)

    return _open


def _rect(w: float, h: float):
    return [{"pts": [[0, 0], [w, 0], [w, h], [0, h]]}]


BODY = {"loops": _rect(100, 60), "tool_d": 6.0, "stepdown": 2.0, "z_rough": -6.0, "feed_xy": 800.0,
        "feed_z": 200.0, "safe_z": 5.0, "margin": 0.0, "post_id": "GRBL", "spindle_rpm": 10000.0}


def _gcode(client, open_gate, **kw):
    open_gate("adaptive_pocket_gcode")
    body = {k: v for k, v in {**BODY, **kw}.items() if v is not None}
    return client.post(GCODE, json=body)


def _spindle_checked(text: str, rpm: int) -> None:
    """Exactly one spindle-on line, S = rpm, after the first move to safe Z, before the first cut."""
    lines = text.splitlines()
    on = [i for i, l in enumerate(lines) if re.match(r"^\s*M0*[34](?!\d)", l)]
    assert len(on) == 1, [lines[i] for i in on]
    assert re.match(rf"^M3 S{rpm}(?!\d)", lines[on[0]]), lines[on[0]]
    safe = next(i for i, l in enumerate(lines) if re.match(r"^G0+\s[^(;]*Z\d", l))
    cut = next(i for i, l in enumerate(lines) if re.match(r"^G0*[123]\s[^(;]*Z-", l))
    assert safe < on[0] < cut, (safe, on[0], cut, lines[: cut + 1])
    assert "S18000" not in text


# --- D26: no header carries a spindle speed; exactly one M3 S<n> per program -----------

def test_no_post_header_names_a_spindle_speed():
    posts = json.loads(PROFILES_JSON.read_text(encoding="utf-8"))
    headers = {p["id"]: [l for l in p.get("header", []) if re.match(r"^\s*M0*[345](?!\d)|.*\bS\d", l)] for p in posts}
    assert headers == {p["id"]: [] for p in posts}


@pytest.mark.parametrize("post", POSTS)
def test_gcode_writes_the_asked_speed_once_after_safe_z(client, open_gate, post):
    r = _gcode(client, open_gate, post_id=post, spindle_rpm=9000)
    assert r.status_code == 200, r.text
    _spindle_checked(r.text, 9000)


def test_a_fractional_speed_is_rounded_up(client, open_gate):
    r = _gcode(client, open_gate, spindle_rpm=12000.4)
    assert r.status_code == 200, r.text
    _spindle_checked(r.text, 12001)


@pytest.mark.parametrize("post", ["GRBL", "LinuxCNC"])
def test_every_batch_program_carries_the_asked_speed(client, open_gate, post):
    open_gate("adaptive_pocket_batch_export")
    r = client.post(BATCH, json={**BODY, "post_id": post, "spindle_rpm": 9000})
    assert r.status_code == 200, r.text
    z = zipfile.ZipFile(io.BytesIO(r.content))
    for n in [n for n in z.namelist() if n.endswith(".nc")]:
        _spindle_checked(z.read(n).decode(), 9000)


def _rect_dxf() -> bytes:
    import ezdxf

    doc = ezdxf.new("R2000")
    doc.header["$INSUNITS"] = 4
    doc.modelspace().add_lwpolyline(RECT_100x60, close=True)
    s = io.StringIO()
    doc.write(s)
    return s.getvalue().encode()


def _mvp(client, open_gate, **form):
    open_gate("rmos_mvp_dxf_to_grbl")
    ask = dict(tool_d=6, z_rough=-6, stepdown=2, feed_xy=500, feed_z=100, safe_z=10, margin=0, **form)
    return client.post(MVP, data={k: str(v) for k, v in ask.items() if v is not None},
                       files={"file": ("p.dxf", io.BytesIO(_rect_dxf()), "application/dxf")})


def test_the_dxf_route_writes_the_asked_speed(client, open_gate):
    r = _mvp(client, open_gate, spindle_rpm=11000)
    assert r.status_code == 200, r.text
    _spindle_checked(r.json()["gcode"]["text"], 11000)


def test_photo_to_gcode_writes_the_asked_speed(route):  # noqa: F811
    r, text = route(spindle_rpm=8000)
    assert r.status_code == 200 and r.json()["ok"] is True, r.text
    _spindle_checked(text, 8000)


def _intent(client, open_gate, **context):
    open_gate("pocketing_intent_gcode")
    body = {"mode": "router_3axis", "units": "mm", "options": {},
            "context": {k: v for k, v in {"stepdown_mm": 2.0, **context}.items() if v is not None},
            "design": {"boundary": [{"x": x, "y": y} for x, y in RECT_100x60], "islands": [],
                       "pocket_depth_mm": 6.0, "tool_diameter_mm": 6.0, "stepover_percent": 50.0}}
    return client.post(INTENT, json=body)


def test_intent_gcode_writes_the_asked_speed(client, open_gate):
    r = _intent(client, open_gate, spindle_rpm=7000)
    assert r.status_code == 200, r.text
    _spindle_checked(r.json()["gcode"], 7000)


# --- D26: the speed is required everywhere ---------------------------------------------

def test_gcode_without_spindle_rpm_is_422(client, open_gate):
    r = _gcode(client, open_gate, spindle_rpm=None)
    assert r.status_code == 422, r.text
    assert any(e["loc"][-1] == "spindle_rpm" for e in r.json()["detail"]), r.text


def test_batch_without_spindle_rpm_is_422(client, open_gate):
    open_gate("adaptive_pocket_batch_export")
    r = client.post(BATCH, json={k: v for k, v in BODY.items() if k != "spindle_rpm"})
    assert r.status_code == 422, r.text
    assert any(e["loc"][-1] == "spindle_rpm" for e in r.json()["detail"]), r.text


def test_the_dxf_route_without_spindle_rpm_is_422(client, open_gate):
    r = _mvp(client, open_gate)
    assert r.status_code == 422, r.text
    assert any(e["loc"][-1] == "spindle_rpm" for e in r.json()["detail"]), r.text


def test_intent_gcode_without_spindle_rpm_is_422(client, open_gate):
    r = _intent(client, open_gate)
    assert r.status_code == 422, r.text
    assert "spindle_rpm is required" in r.json()["detail"]["message"]


# --- D27: machine limits ---------------------------------------------------------------

@pytest.mark.parametrize("ask, names", [
    ({"feed_xy": 9000.0}, "limits.feed_xy 1200"),
    ({"loops": _rect(400, 60)}, "travel 300 mm"),
    ({"spindle_rpm": 18000.0}, "spindle.max_rpm 12000"),
    ({"spindle_rpm": 12000.4}, "spindle 12001 rpm"),  # checked with the rounded-up value
])
def test_a_job_beyond_the_3018_is_422_naming_the_limit(client, open_gate, ask, names):
    r = _gcode(client, open_gate, machine_profile_id=PROFILE, **ask)
    assert r.status_code == 422, r.text
    assert names in r.json()["detail"]["message"], r.text


def test_the_same_job_without_a_profile_gives_a_program(client, open_gate):
    r = _gcode(client, open_gate, feed_xy=9000.0, loops=_rect(400, 60), spindle_rpm=18000.0)
    assert r.status_code == 200, r.text
    lines = r.text.splitlines()
    assert [l for l in lines if l.split()[:1] == ["M3"] or l.startswith("M3 ")] == ["M3 S18000"]  # the asked speed, once


def test_every_violation_is_named_at_once(client, open_gate):
    r = _gcode(client, open_gate, machine_profile_id=PROFILE, feed_xy=9000.0, loops=_rect(400, 60), spindle_rpm=18000.0)
    assert r.status_code == 422, r.text
    msg = r.json()["detail"]["message"]
    assert all(s in msg for s in ("limits.feed_xy", "travel 300 mm", "spindle.max_rpm")), msg


def test_an_unknown_machine_profile_is_422(client, open_gate):
    """It used to answer 404 'Profile not found' (get_profile's HTTPException)."""
    r = _gcode(client, open_gate, machine_profile_id="NoSuchMachine")
    assert r.status_code == 422, r.text
    assert "NoSuchMachine" in r.json()["detail"]["message"]


def test_guard_a_job_within_the_3018_gives_a_program(client, open_gate):
    """Guard (passes on main too): the check refuses only what exceeds a limit."""
    r = _gcode(client, open_gate, machine_profile_id=PROFILE, spindle_rpm=10000.0)
    assert r.status_code == 200, r.text


def test_intent_gcode_checks_the_profile_too(client, open_gate):
    r = _intent(client, open_gate, spindle_rpm=18000.0, machine_profile_id=PROFILE)
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["error"] == "MACHINE_LIMITS" and "spindle.max_rpm 12000" in r.text


def test_intent_gcode_refuses_an_unknown_profile(client, open_gate):
    r = _intent(client, open_gate, spindle_rpm=9000.0, machine_profile_id="NoSuchMachine")
    assert r.status_code == 422, r.text
    assert "NoSuchMachine" in r.json()["detail"]["message"]


# --- open item 118: a learned factor may slow, raises only on opt-in --------------------

def _cut_feeds(text: str):
    return [float(f) for l in text.splitlines() if l.startswith("G1") and ("X" in l or "Y" in l) for f in F.findall(l)]


def test_a_learned_factor_does_not_raise_a_cut_without_opt_in(client, open_gate):
    r = _gcode(client, open_gate, session_override_factor=1.25)
    assert r.status_code == 200, r.text
    assert max(_cut_feeds(r.text)) == pytest.approx(800.0)


def test_a_learned_factor_raises_a_cut_only_when_the_request_opts_in(client, open_gate):
    r = _gcode(client, open_gate, session_override_factor=1.25, session_override_may_raise=True)
    assert r.status_code == 200, r.text
    assert max(_cut_feeds(r.text)) == pytest.approx(1000.0)


def test_guard_a_learned_factor_still_slows_a_cut(client, open_gate):
    """Guard (passes on main too)."""
    r = _gcode(client, open_gate, session_override_factor=0.8)
    assert r.status_code == 200, r.text
    assert max(_cut_feeds(r.text)) == pytest.approx(640.0)


# --- open item 117: inline_min_f is gone ------------------------------------------------

def test_no_post_profile_carries_inline_min_f():
    assert "inline_min_f" not in PROFILES_JSON.read_text(encoding="utf-8")


@pytest.mark.parametrize("route_key, path", [("adaptive_pocket_gcode", GCODE), ("adaptive_pocket_batch_export", BATCH)])
def test_a_request_may_not_send_inline_min_f(client, open_gate, route_key, path):
    open_gate(route_key)
    r = client.post(path, json={**BODY, "adaptive_feed_override": {"mode": "inline_f", "inline_min_f": 100}})
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["error"] == "FIELD_NOT_ACCEPTED"


def test_build_program_refuses_inline_min_f():
    from app.cam.planner_input_error import PlannerInputError
    from app.cam.pocket_program import build_program

    moves = [{"code": "G0", "z": 5.0}, {"code": "G0", "x": 1.0, "y": 1.0}, {"code": "G1", "z": -1.0, "f": 100.0}]
    with pytest.raises(PlannerInputError, match="inline_min_f"):
        build_program(moves, "GRBL", 9000, feed_override={"mode": "inline_f", "inline_min_f": 120})
