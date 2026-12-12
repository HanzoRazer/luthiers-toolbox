"""POCKET-R8a: one program builder; the bytes hashed are the bytes sent.

Reproduced on /gcode for all five posts: export_gcode wrapped the finished
program in a second header and footer, so every program had two unit codes
and two program ends (the judge: "code after program end"), and
X-GCode-SHA256 was the hash of the text before that second wrap.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import zipfile

import pytest

from _gcode_judge import read_program
from _pocket_cut_metrics import RECT_100x60

POSTS = ["GRBL", "Mach4", "LinuxCNC", "PathPilot", "MASSO"]
BODY = {"loops": [{"pts": RECT_100x60}], "tool_d": 6.0, "feed_z": 300.0, "z_rough": -3.0, "stepdown": 1.5,
        "spindle_rpm": 12000.0}  # POCKET-R9b (D26): required
END = re.compile(r"^\s*M0*(2|30)\b")
UNITS = re.compile(r"^\s*G2[01]\b")


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app)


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


def _well_formed(text: str, post: str) -> None:
    lines = text.splitlines()
    ends = [i for i, l in enumerate(lines) if END.match(l)]
    assert len(ends) == 1 and ends[0] == len(lines) - 1, (post, [lines[i] for i in ends], lines[-3:])
    assert sum(bool(UNITS.match(l)) for l in lines) == 1, post
    faults = read_program(text, "GRBL" if post == "GRBL" else "generic").faults
    assert faults == [], (post, faults[:5])


@pytest.mark.parametrize("post", POSTS)
def test_gcode_is_one_well_formed_program_and_its_hash_is_of_the_bytes_sent(client, open_gate, post):
    open_gate("adaptive_pocket_gcode")
    r = client.post("/api/cam/pocket/adaptive/gcode", json={**BODY, "post_id": post})
    assert r.status_code == 200, r.text
    assert r.headers["X-GCode-SHA256"] == hashlib.sha256(r.content).hexdigest()
    _well_formed(r.text, post)


@pytest.mark.parametrize("post", ["GRBL", "LinuxCNC"])
def test_every_batch_mode_is_one_well_formed_program(client, open_gate, post):
    open_gate("adaptive_pocket_batch_export")
    r = client.post("/api/cam/pocket/adaptive/batch_export", json={**BODY, "post_id": post})
    assert r.status_code == 200, r.text
    z = zipfile.ZipFile(io.BytesIO(r.content))
    programs = [n for n in z.namelist() if n.endswith(".nc")]
    # POCKET-R9a (D25): GRBL names no M-codes it accepts, so no mcode file; the manifest says why
    assert len(programs) == (2 if post == "GRBL" else 3), programs
    manifest = json.loads(z.read(next(n for n in z.namelist() if n.endswith("_manifest.json"))))
    assert ("mcode" in manifest["skipped"]) == (post == "GRBL"), manifest
    for n in programs:
        _well_formed(z.read(n).decode(), f"{post}:{n}")


def test_gcode_route_still_answers_409_first(client):
    assert client.post("/api/cam/pocket/adaptive/gcode", json={**BODY, "post_id": "GRBL"}).status_code == 409


# --- build_program itself ---------------------------------------------------

MOVES = [{"code": "G0", "z": 5.0}, {"code": "G0", "x": 10.0, "y": 10.0},
         {"code": "G1", "z": -1.0, "f": 300.0}, {"code": "G1", "x": 20.0, "y": 10.0, "f": 1200.0},
         {"code": "G0", "z": 5.0}]


def test_unknown_post_raises():
    from app.cam.planner_input_error import PlannerInputError
    from app.cam.pocket_program import build_program

    with pytest.raises(PlannerInputError, match="Unknown post_id"):
        build_program(MOVES, "NoSuchPost", 12000)


def test_spindle_rpm_sets_the_s_word():
    from app.cam.pocket_program import build_program

    text = build_program(MOVES, "GRBL", spindle_rpm=12000)
    assert [l for l in text.splitlines() if re.match(r"^\s*M0*3(?!\d)", l)] == ["M3 S12000"]


# POCKET-R9b (D26) replaced the two dry-run tests: spindle_rpm=0 used to drop the
# spindle line (and was refused for any program that cuts); now there is no dry run.
@pytest.mark.parametrize("rpm", [0, -1, None])
def test_a_spindle_speed_of_zero_or_none_is_refused(rpm):
    from app.cam.planner_input_error import PlannerInputError
    from app.cam.pocket_program import build_program

    with pytest.raises(PlannerInputError, match="spindle_rpm is required"):
        build_program(MOVES, "GRBL", spindle_rpm=rpm)


def test_a_program_that_cuts_nothing_is_refused():
    from app.cam.planner_input_error import PlannerInputError
    from app.cam.pocket_program import build_program

    air = [{"code": "G0", "z": 5.0}, {"code": "G0", "x": 10.0, "y": 10.0}, {"code": "G1", "x": 20.0, "y": 10.0, "f": 1200.0}]
    with pytest.raises(PlannerInputError, match="nothing to cut"):
        build_program(air, "GRBL", spindle_rpm=12000)


def test_xy_before_safe_z_is_a_defect_not_an_input_error():
    from app.cam.planner_input_error import PlannerInputError
    from app.cam.pocket_program import build_program

    with pytest.raises(ValueError) as e:
        build_program([{"code": "G0", "x": 1.0, "y": 1.0}] + MOVES, "GRBL", 12000)
    assert not isinstance(e.value, PlannerInputError)


# --- batch: only input errors are a client error (open item 30, batch part) --

def test_batch_unknown_post_is_422_naming_it(client, open_gate):
    open_gate("adaptive_pocket_batch_export")
    r = client.post("/api/cam/pocket/adaptive/batch_export", json={**BODY, "post_id": "NoSuchPost"})
    assert r.status_code == 422, r.text
    assert "NoSuchPost" in r.json()["detail"]["message"]


@pytest.mark.allow_missing_request_id  # an unhandled error never reaches the request-id middleware
def test_batch_reports_a_plain_value_error_as_500_not_bad_geometry(open_gate, monkeypatch):
    """Batch used to turn every ValueError into 400 GEOMETRY_ERROR, hiding real defects."""
    import importlib

    from fastapi.testclient import TestClient

    from app.main import app

    open_gate("adaptive_pocket_batch_export")
    br = importlib.import_module("app.routers.adaptive.batch_router")

    def boom(*_a, **_kw):
        raise ValueError("injected defect")

    monkeypatch.setattr(br, "plan", boom)  # exists before and after the fix
    r = TestClient(app, raise_server_exceptions=False).post(
        "/api/cam/pocket/adaptive/batch_export", json={**BODY, "post_id": "GRBL"})
    assert r.status_code == 500, r.text
