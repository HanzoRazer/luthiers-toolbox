"""POCKET-R8c: the DXF-to-GRBL route cuts every pocket the DXF draws, as drawn.

Reproduced on /api/rmos/wrap/mvp/dxf-to-grbl (gate opened inside the test),
every case answering 200 ok:
- a CIRCLE island was never read: 214 cut points fell inside it;
- the second of two pockets became an island of the first: 0 cuts in it;
- an island drawn before its boundary became the boundary: 0 cuts at all;
- bulged (arc) polyline segments were read as their vertices: a rounded slot
  reaching X 80 was cut only to X 68;
- an open polyline was closed silently; an open LINE was ignored;
- $INSUNITS was ignored: an inch file was cut as millimetres (0 cuts).
"""
from __future__ import annotations

import io
import math
import re

import pytest

from _gcode_judge import read_program

ROUTE = "/api/rmos/wrap/mvp/dxf-to-grbl"
ASK = {"tool_d": 6, "z_rough": -3, "stepdown": 3, "feed_xy": 500, "feed_z": 100, "safe_z": 10,
       "spindle_rpm": 12000}  # POCKET-R9b (D26): required


def _dxf(build, insunits=4) -> bytes:
    import ezdxf

    doc = ezdxf.new("R2000")
    if insunits is not None:
        doc.header["$INSUNITS"] = insunits
    build(doc.modelspace())
    s = io.StringIO()
    doc.write(s)
    return s.getvalue().encode()


def _rect(m, x0, y0, x1, y1):
    return m.add_lwpolyline([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], close=True)


def _slot(m):
    """Capsule 0..80 x 0..20: two straight sides, two half-circle (bulge 1) ends."""
    m.add_lwpolyline([(10, 0, 0, 0, 0), (70, 0, 0, 0, 1), (70, 20, 0, 0, 0), (10, 20, 0, 0, 1)], format="xyseb", close=True)


def _capsule_dist(x, y):
    return math.hypot(x - min(max(x, 10.0), 70.0), y - 10.0)


def _cuts(text):
    """XY endpoint of every feed move made below Z0."""
    x = y = z = 0.0
    out = []
    for line in text.splitlines():
        w = dict(re.findall(r"([XYZ])(-?\d+\.?\d*)", line))
        x, y, z = float(w.get("X", x)), float(w.get("Y", y)), float(w.get("Z", z))
        if re.match(r"^G0*[123]\b", line) and z < 0 and ("X" in w or "Y" in w):
            out.append((x, y))
    return out


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app)


@pytest.fixture
def post(client, monkeypatch):
    """POST a DXF to the route with its readiness record opened inside this test only."""
    import app.cam.generator_readiness as readiness
    from app.cam.generator_readiness import GeneratorReadiness, GeneratorReadinessRecord

    key = "rmos_mvp_dxf_to_grbl"
    permitting = dict(readiness.GENERATOR_READINESS)
    permitting[key] = GeneratorReadinessRecord(
        route=key, readiness=GeneratorReadiness.GOVERNED_BY_ASSET_AUTHORITY, reason="test only", exit_condition="test only")
    monkeypatch.setattr(readiness, "GENERATOR_READINESS", permitting)

    def _post(dxf: bytes, **form):
        data = dict(ASK, **form)
        return client.post(ROUTE, data={k: str(v) for k, v in data.items()},
                           files={"file": ("p.dxf", io.BytesIO(dxf), "application/dxf")})

    return _post


def _program(r):
    assert r.status_code == 200, r.text
    assert r.json()["ok"] is True
    return r.json()["gcode"]["text"]


# --- the six handoff cases, on the route -------------------------------------

def _cut_segments(text):
    """(start, end, line) of every straight feed move made below Z0. Arcs are refused, not skipped."""
    x = y = z = 0.0
    out = []
    for line in text.splitlines():
        w = dict(re.findall(r"([XYZ])(-?\d+\.?\d*)", line))
        x0, y0 = x, y
        x, y, z = float(w.get("X", x)), float(w.get("Y", y)), float(w.get("Z", z))
        assert not re.match(r"^G0*[23]\b", line), f"arc move {line!r}: this check reads straight moves only"
        if re.match(r"^G0*1\b", line) and z < 0 and ("X" in w or "Y" in w):
            out.append(((x0, y0), (x, y), line))
    return out


def _segment_distance(p, a, b):
    """Distance from point p to segment a-b."""
    (px, py), (ax, ay), (bx, by) = p, a, b
    dx, dy = bx - ax, by - ay
    t = 0.0 if dx == dy == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def test_segment_check_catches_a_cut_through_the_island_between_outside_endpoints():
    """Non-vacuity: both endpoints are outside the island, the move between them crosses it."""
    segs = _cut_segments("G1 Z-1 F100\nG1 X30 Y30 F500\nG1 X70 Y30\n")
    assert min(_segment_distance((50, 30), a, b) for a, b, _ in segs) < 13 - 0.05
    assert all(math.hypot(b[0] - 50, b[1] - 30) >= 13 - 0.05 for _, b, _ in segs)


def test_round_island_is_left_standing(post):
    t = _program(post(_dxf(lambda m: (_rect(m, 0, 0, 100, 60), m.add_circle((50, 30), 10)))))
    segs = _cut_segments(t)
    assert segs
    # whole segment, not endpoints: the tool centre (r3) stays 10 + 3 mm from the island centre
    inside = [ln for a, b, ln in segs if _segment_distance((50, 30), a, b) < 10 + 3 - 0.05]
    assert inside == [], f"{len(inside)} cut segments pass inside the r10 island (tool r3), first {inside[:2]}"


def test_two_pockets_are_both_cut(post):
    r = post(_dxf(lambda m: (_rect(m, 0, 0, 40, 40), _rect(m, 60, 0, 100, 40))))
    cuts = _cuts(_program(r))
    assert r.json()["pocket_count"] == 2
    assert sum(x < 50 for x, _ in cuts) > 0 and sum(x > 50 for x, _ in cuts) > 0


def test_island_drawn_first_gives_the_same_program_as_island_drawn_last(post):
    last = _program(post(_dxf(lambda m: (_rect(m, 0, 0, 100, 60), _rect(m, 40, 20, 60, 40)))))
    first = _program(post(_dxf(lambda m: (_rect(m, 40, 20, 60, 40), _rect(m, 0, 0, 100, 60)))))
    assert _cuts(first), "island drawn first: nothing was cut"
    assert first == last


def test_rounded_slot_keeps_its_arcs_to_005_mm(post):
    cuts = _cuts(_program(post(_dxf(_slot), tool_d=4)))
    # tool r2: the outermost pass reaches X 78 in the round end; vertices alone stop at 68
    assert max(x for x, _ in cuts) >= 78 - 0.05
    assert max(_capsule_dist(x, y) for x, y in cuts) <= 10 - 2 + 0.05


@pytest.mark.parametrize("build, names", [
    (lambda m: (_rect(m, 0, 0, 100, 60), m.add_line((120, 0), (150, 0))), "LINE"),
    (lambda m: m.add_lwpolyline([(0, 0), (100, 0), (100, 60), (0, 60)], close=False), None),
])
def test_an_open_curve_is_422_not_closed_or_ignored(post, build, names):
    r = post(_dxf(build))
    assert r.status_code == 422, r.text
    if names:
        msg = r.json()["detail"]["message"]
        assert names in msg and "handle" in msg and "open" in msg


def test_an_inch_file_cuts_the_same_as_the_mm_file(post):
    mm = _program(post(_dxf(lambda m: _rect(m, 0, 0, 101.6, 50.8), insunits=4)))
    inch = _program(post(_dxf(lambda m: _rect(m, 0, 0, 4, 2), insunits=1)))
    assert _cuts(inch)
    assert inch == mm


# --- units, crossings, joins ---------------------------------------------------

def test_a_metres_header_on_mm_geometry_is_422_naming_the_units(post):
    # ezdxf.new() writes $INSUNITS=6 unless told otherwise
    r = post(_dxf(lambda m: _rect(m, 0, 0, 100, 60), insunits=6))
    assert r.status_code == 422
    assert r.json()["detail"]["reason"] == "DXF_POCKETS_UNREADABLE"
    assert "$INSUNITS" in r.json()["detail"]["message"]


def test_a_file_with_no_units_is_read_as_mm_with_a_warning(post):
    r = post(_dxf(lambda m: _rect(m, 0, 0, 100, 60), insunits=0))
    assert max(x for x, _ in _cuts(_program(r))) == pytest.approx(97, abs=0.5)
    assert any("$INSUNITS" in w for w in r.json()["warnings"])


def test_crossing_loops_are_422(post):
    r = post(_dxf(lambda m: (_rect(m, 0, 0, 60, 60), _rect(m, 40, 20, 100, 40))))
    assert r.status_code == 422
    assert "cross" in str(r.json()["detail"])


def test_pockets_are_joined_at_safe_z_and_the_program_is_clean(post):
    t = _program(post(_dxf(lambda m: (_rect(m, 0, 0, 40, 40), _rect(m, 60, 0, 100, 40)))))
    x = z = 0.0
    joins = []  # XY rapids that travel from pocket A (x < 50) to pocket B (x > 50)
    for line in t.splitlines():
        w = dict(re.findall(r"([XYZ])(-?\d+\.?\d*)", line))
        x0, x, z = x, float(w.get("X", x)), float(w.get("Z", z))
        if line.startswith("G0") and ("X" in w or "Y" in w):
            assert z >= 10, f"rapid in XY below safe Z: {line!r} at Z{z}"
            if x0 < 50 < x:
                joins.append(line)
    # Without a join there is nothing for the safe-Z check to judge (one pocket cut).
    assert joins, "no rapid from the first pocket to the second: the second pocket was not reached"
    assert read_program(t).faults == []


def test_route_still_answers_409_first(client):
    r = client.post(ROUTE, data={"spindle_rpm": "12000"}, files={"file": ("p.dxf", io.BytesIO(b"junk"), "application/dxf")})
    assert r.status_code == 409


# --- read_pockets itself ---------------------------------------------------------

def test_read_pockets_nesting_is_by_containment_not_drawing_order():
    from app.cam.dxf_pockets import read_pockets

    def build(order):
        def _b(m):
            shapes = {
                "outer": lambda: _rect(m, 0, 0, 100, 100),
                "island": lambda: _rect(m, 20, 20, 80, 80),
                "inner": lambda: _rect(m, 40, 40, 60, 60),  # inside the island: a pocket again
            }
            for k in order:
                shapes[k]()
        return _b

    a = read_pockets(_dxf(build(["outer", "island", "inner"])), None)
    b = read_pockets(_dxf(build(["inner", "island", "outer"])), None)
    assert a == b
    assert len(a) == 2 and [len(isl) for _, isl in a] == [1, 0]


def test_read_pockets_flattens_arcs_within_005_mm():
    from app.cam.dxf_pockets import read_pockets

    [(boundary, islands)] = read_pockets(_dxf(_slot), None)
    assert islands == []
    assert max(abs(_capsule_dist(x, y) - 10) for x, y in boundary) <= 0.05
    assert max(x for x, _ in boundary) >= 80 - 0.05


@pytest.mark.parametrize("build, kind", [
    (lambda m: (_rect(m, 0, 0, 100, 60), m.add_lwpolyline([(0, 0), (10, 0), (10, 10)])), "LWPOLYLINE"),
    (lambda m: (_rect(m, 0, 0, 100, 60), m.add_arc((50, 30), 5, 0, 90)), "ARC"),
    (lambda m: (_rect(m, 0, 0, 100, 60), m.add_solid([(0, 0), (1, 0), (0, 1)])), "SOLID"),
])
def test_read_pockets_names_the_entity_it_cannot_cut(build, kind):
    from app.cam.dxf_pockets import DxfPocketError, read_pockets

    with pytest.raises(DxfPocketError, match=rf"{kind} \(handle [0-9A-F]+\)"):
        read_pockets(_dxf(build), None)
