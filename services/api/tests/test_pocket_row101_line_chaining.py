"""Open item 101: read_pockets chains LINE entities into closed loops (Ross's ruling).

Reproduced on main a22be501: an R12 100 x 60 mm rectangle drawn as four LINEs
(the free-tier DXF standard writes LINE only) -> 422 'LINE (handle ..) is open'.

Now LINE ends that meet within 0.001 mm (after unit scaling) are one vertex and
the LINEs are walked into loops. A gap, a dangling end or a branch is 422 naming
the LINE handles; nothing is bridged.
"""
from __future__ import annotations

import io
import random

import pytest

ROUTE = "/api/rmos/wrap/mvp/dxf-to-grbl"
ASK = {"tool_d": 6, "z_rough": -3, "stepdown": 3, "feed_xy": 500, "feed_z": 100, "safe_z": 10,
       "spindle_rpm": 12000}  # POCKET-R9b (D26): required
RECT = [(0, 0), (100, 0), (100, 60), (0, 60)]
ISLAND = [(40, 20), (60, 20), (60, 40), (40, 40)]


def _dxf(build, version="R2000", insunits=4) -> bytes:
    import ezdxf

    doc = ezdxf.new(version)
    if insunits is not None and version != "R12":
        doc.header["$INSUNITS"] = insunits
    build(doc.modelspace())
    s = io.StringIO()
    doc.write(s)
    return s.getvalue().encode()


def _edges(pts):
    return list(zip(pts, pts[1:] + pts[:1]))


def _lines(m, pts, order=None, flip=()):
    """One LINE per edge of the closed polygon ``pts``, in ``order``, some drawn backwards."""
    edges = _edges(pts)
    for i in order or range(len(edges)):
        a, b = edges[i]
        m.add_line(*((b, a) if i in flip else (a, b)))


def _poly(m, pts):
    m.add_lwpolyline(pts, close=True)


@pytest.fixture
def post(monkeypatch):
    from fastapi.testclient import TestClient

    import app.cam.generator_readiness as readiness
    from app.cam.generator_readiness import GeneratorReadiness, GeneratorReadinessRecord
    from app.main import app

    key = "rmos_mvp_dxf_to_grbl"
    permitting = dict(readiness.GENERATOR_READINESS)
    permitting[key] = GeneratorReadinessRecord(
        route=key, readiness=GeneratorReadiness.GOVERNED_BY_ASSET_AUTHORITY, reason="test only", exit_condition="test only")
    monkeypatch.setattr(readiness, "GENERATOR_READINESS", permitting)
    client = TestClient(app)

    def _post(dxf: bytes):
        return client.post(ROUTE, data={k: str(v) for k, v in ASK.items()},
                           files={"file": ("p.dxf", io.BytesIO(dxf), "application/dxf")})

    return _post


def _program(r):
    assert r.status_code == 200, r.text
    return r.json()["gcode"]["text"]


def _read(dxf):
    from app.cam.dxf_pockets import read_pockets

    return read_pockets(dxf, None)


# --- closed LINE outlines are read ------------------------------------------------

def test_an_r12_line_rectangle_cuts_the_same_program_as_the_closed_polyline(post):
    lines = _program(post(_dxf(lambda m: _lines(m, RECT), version="R12")))
    poly = _program(post(_dxf(lambda m: _poly(m, RECT))))  # R2000, mm (R12 has no LWPOLYLINE)
    assert "G1" in lines and lines == poly


def test_drawing_order_and_direction_do_not_change_the_loop():
    rnd = random.Random(101)
    want = _read(_dxf(lambda m: _poly(m, RECT)))
    for _ in range(5):
        order = rnd.sample(range(4), 4)
        flip = {i for i in range(4) if rnd.random() < 0.5}
        assert _read(_dxf(lambda m: _lines(m, RECT, order, flip))) == want, (order, flip)


def test_a_line_island_is_kept_as_an_island(post):
    [(boundary, islands)] = _read(_dxf(lambda m: (_lines(m, RECT), _lines(m, ISLAND, flip={1, 3}))))
    assert len(islands) == 1 and len(boundary) == 5
    lines = _program(post(_dxf(lambda m: (_lines(m, RECT), _lines(m, ISLAND)))))
    poly = _program(post(_dxf(lambda m: (_poly(m, RECT), _poly(m, ISLAND)))))
    assert lines == poly


def test_ends_within_0001_mm_are_one_vertex():
    shifted = [(0, 0), (100, 0), (100, 60), (0, 60)]

    def build(m):
        _lines(m, shifted[:3] + [(0, 60)], order=[0, 1, 2])
        m.add_line((0.0, 60.0), (0.0004, 0.0007))  # back to the start, 0.0008 mm off
    [(boundary, _)] = _read(_dxf(build))
    assert len(boundary) == 5


def test_an_inch_line_rectangle_reads_as_the_mm_one():
    inch = _read(_dxf(lambda m: _lines(m, [(0, 0), (4, 0), (4, 2), (0, 2)]), insunits=1))
    mm = _read(_dxf(lambda m: _lines(m, [(0, 0), (101.6, 0), (101.6, 50.8), (0, 50.8)]), insunits=4))
    assert [[(round(x, 6), round(y, 6)) for x, y in b] for b, _ in inch] == [[(round(x, 6), round(y, 6)) for x, y in b] for b, _ in mm]


# --- gaps, dangling ends, branches are refused, naming the LINEs -------------------

def _refusal(build):
    from app.cam.dxf_pockets import DxfPocketError

    with pytest.raises(DxfPocketError) as e:
        _read(_dxf(build))
    return str(e.value)


def test_a_gap_is_refused_naming_the_line_and_the_gap():
    def build(m):
        _lines(m, RECT, order=[0, 1, 2])
        m.add_line((0, 60), (0, 0.01))  # stops 0.01 mm short of the start
    msg = _refusal(build)
    assert "LINE (handle" in msg and "open end" in msg and "0.0100 mm away" in msg


def test_a_gap_just_over_the_tolerance_is_refused():
    """Pins 0.001 mm from outside: 0.0008 joins (above), 0.0012 must not."""
    def build(m):
        _lines(m, RECT, order=[0, 1, 2])
        m.add_line((0, 60), (0, 0.0012))
    msg = _refusal(build)
    assert "open end" in msg and "0.0012 mm away" in msg


def test_guard_a_closed_outline_of_lines_and_an_arc_is_still_refused():
    """Guard for open item 115 (fail-closed until Ross rules): only LINEs are chained,
    so a rectangle with one filleted corner (LINEs + ARC, closed) is refused as open."""
    def build(m):
        m.add_line((0, 0), (100, 0))
        m.add_line((100, 0), (100, 55))
        m.add_arc((95, 55), 5, 0, 90)  # (100, 55) -> (95, 60)
        m.add_line((95, 60), (0, 60))
        m.add_line((0, 60), (0, 0))
    msg = _refusal(build)
    assert "ARC (handle" in msg and "is open" in msg


def test_a_dangling_end_is_refused():
    msg = _refusal(lambda m: (_lines(m, RECT), m.add_line((0, 0), (-10, 0))))
    assert "open end at (-10.000, 0.000)" in msg


def test_a_branch_is_refused_naming_every_line_at_the_vertex():
    msg = _refusal(lambda m: (_lines(m, RECT), m.add_line((0, 0), (100, 60))))
    assert "branch of 3 ends" in msg and msg.count(",") >= 2


def test_a_zero_length_line_is_refused():
    msg = _refusal(lambda m: (_lines(m, RECT), m.add_line((50, 30), (50, 30.0005))))
    assert "zero length" in msg


def test_guard_route_answers_a_gap_with_422_naming_the_line(post):
    """Guard, passes on main too (main refuses every open LINE); the reason and the name must stay."""
    def build(m):
        _lines(m, RECT, order=[0, 1, 2])
        m.add_line((0, 60), (0, 5))
    r = post(_dxf(build))
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["reason"] == "DXF_POCKETS_UNREADABLE"
    assert "LINE (handle" in r.json()["detail"]["message"]
