"""Regression checks for the four open PR #506 findings.

1. Soundhole containment: a hole outside the body, or one reaching its edge, is refused.
2. Self-intersection: a crossing outline is refused even when its net area is positive.
3. Closure: segments close by construction; the former closure check could not fail
   and is removed. A source that repeats its first vertex is still refused.
4. Router: a datum-contract refusal at a G-code route is 422, not 500, if the
   readiness gate is lifted.

Each refusal case also shows that the shape got past the checks that existed
before, so the new check is the one doing the work. Expected values come from
closed-form geometry, not from the implementation.
"""

from __future__ import annotations

import importlib
import math

import pytest

from app.instrument_geometry.body.j45_checks import require_simple_perimeter
from app.instrument_geometry.body.j45_datum import (
    ArcVertex,
    Calibration,
    J45PerimeterSource,
    J45SoundholeSource,
    ResolvedPerimeter,
    ResolvedSegment,
    profile_measures,
    resolve_j45,
    stored_j45_perimeter_candidate,
)
from app.instrument_geometry.datum import (
    DatumContractError,
    EvidenceClass,
    FeatureRole,
    Frame,
    LinearUnits,
    identity,
)

FRAME = Frame("design", LinearUnits.MILLIMETRE, "neck_end_centerline", "+X", "+Y_tail")
QUARTER = math.tan(math.pi / 8.0)
# 20 x 10 rectangle; the closing edge (0,10) -> (0,0) is a CCW quarter arc,
# center (5, 5), radius 5*sqrt(2), reaching x = 5 - 5*sqrt(2) (about -2.07).
ARC_RECT = (
    ArcVertex(0.0, 0.0, 0.0),
    ArcVertex(20.0, 0.0, 0.0),
    ArcVertex(20.0, 10.0, 0.0),
    ArcVertex(0.0, 10.0, QUARTER),
)
ARC_CENTER = (5.0, 5.0)
ARC_RADIUS = 5.0 * math.sqrt(2.0)
# A U: two 10-wide arms joined by a 10-high base; the notch is x 10..20, y 10..30.
U_SHAPE = (
    ArcVertex(0.0, 0.0, 0.0),
    ArcVertex(30.0, 0.0, 0.0),
    ArcVertex(30.0, 30.0, 0.0),
    ArcVertex(20.0, 30.0, 0.0),
    ArcVertex(20.0, 10.0, 0.0),
    ArcVertex(10.0, 10.0, 0.0),
    ArcVertex(10.0, 30.0, 0.0),
    ArcVertex(0.0, 30.0, 0.0),
)


def _perimeter(vertices: tuple[ArcVertex, ...]) -> J45PerimeterSource:
    return J45PerimeterSource(
        variant="j45", revision="synthetic-1", locator="tests", frame=FRAME,
        role=FeatureRole.FINISHED_OUTSIDE, evidence_class=EvidenceClass.SYNTHETIC,
        vertices=vertices, authority_id="synthetic-fixture", calibration=Calibration("cal-1"),
    )


def _soundhole(center: tuple[float, float], diameter: float) -> J45SoundholeSource:
    return J45SoundholeSource(
        variant="j45", revision="synthetic-1", locator="tests", frame=FRAME,
        role=FeatureRole.SOUNDHOLE, evidence_class=EvidenceClass.SYNTHETIC,
        center_x=center[0], center_y=center[1], diameter=diameter,
        authority_id="synthetic-fixture", calibration=Calibration("cal-1"),
    )


def _resolve(vertices, center, diameter):
    return resolve_j45(_perimeter(vertices), _soundhole(center, diameter), (identity(FRAME, "stay"),))


def _segments(vertices: tuple[ArcVertex, ...]) -> tuple[ResolvedSegment, ...]:
    """Segments as resolve_j45 builds them under an identity mapping."""
    return tuple(
        ResolvedSegment((v.x, v.y), (vertices[(i + 1) % len(vertices)].x, vertices[(i + 1) % len(vertices)].y), v.bulge)
        for i, v in enumerate(vertices)
    )


def _signed_area(vertices: tuple[ArcVertex, ...]) -> float:
    perimeter = ResolvedPerimeter(provenance=None, frame=FRAME, segments=_segments(vertices))  # type: ignore[arg-type]
    return profile_measures(perimeter)["signed_area"]


def _refused(vertices, center, diameter) -> str:
    with pytest.raises(DatumContractError) as caught:
        _resolve(vertices, center, diameter)
    return caught.value.code


# --- 1. Soundhole containment ----------------------------------------------


@pytest.mark.parametrize(
    ("center", "diameter", "why"),
    [
        ((500.0, 500.0), 4.0, "far outside the body"),
        ((15.0, 20.0), 4.0, "in the U's notch: inside the bounding box, outside the body"),
        ((25.0, 5.0), 12.0, "center inside, circle crosses the base and right edge"),
        ((25.0, 5.0), 10.0, "center inside, circle touches the base (clearance exactly 0)"),
    ],
)
def test_soundhole_not_inside_the_body_is_refused(center, diameter, why) -> None:
    assert _refused(U_SHAPE, center, diameter) == "soundhole_outside", why


def test_soundhole_with_clearance_resolves() -> None:
    resolved = _resolve(U_SHAPE, (25.0, 5.0), 9.0)  # 0.5 mm from the base and both sides
    assert resolved.soundhole.center == pytest.approx((25.0, 5.0))


def test_containment_uses_the_true_arc_not_its_chord() -> None:
    # Left of the chord x = 0 but inside the arc: arc clearance is R - |c - C| - r.
    center = (-1.0, 5.0)
    clearance = ARC_RADIUS - math.hypot(center[0] - ARC_CENTER[0], center[1] - ARC_CENTER[1])
    assert clearance == pytest.approx(1.0711, abs=1e-4)
    assert _resolve(ARC_RECT, center, 2.0 * (clearance - 0.01)).soundhole.center == pytest.approx(center)
    assert _refused(ARC_RECT, center, 2.0 * (clearance + 0.01)) == "soundhole_outside"


# Review round 3: the containment ray must not miscount at vertices or along edges.
RECT_40X30 = (
    ArcVertex(0.0, 0.0, 0.0),
    ArcVertex(40.0, 0.0, 0.0),
    ArcVertex(40.0, 30.0, 0.0),
    ArcVertex(0.0, 30.0, 0.0),
)


@pytest.mark.parametrize(
    "center",
    [
        (0.0, -10.0),    # reviewer's fixture: aligned with the left edge, below the body
        (0.001, -10.0),  # reviewer's control just off the edge line
        (40.0, -10.0), (0.0, 40.0), (40.0, 40.0),  # aligned with the other vertical edges
        (-10.0, 0.0), (-10.0, 30.0), (50.0, 0.0), (50.0, 30.0),  # aligned with horizontal edges
    ],
)
def test_outside_point_aligned_with_an_edge_is_refused(center) -> None:
    assert _refused(RECT_40X30, center, 4.0) == "soundhole_outside"


@pytest.mark.parametrize("center", [(20.0, 15.0), (3.0, 15.0), (20.0, 3.0), (37.0, 27.0)])
def test_interior_point_of_the_rectangle_resolves(center) -> None:
    assert _resolve(RECT_40X30, center, 4.0).soundhole.center == pytest.approx(center)


# Rectangle whose right side is a line (20,0)->(20,5) then an outward arc (20,5)->(20,10).
# Bulge 0.5: center (18.125, 7.5), radius 3.125, and (20, 5) sits at angle -atan(4/3),
# not at a top or bottom of the circle. The ray y = 5 passes exactly through that vertex.
ARC_LINE_VERTEX = (
    ArcVertex(0.0, 0.0, 0.0),
    ArcVertex(20.0, 0.0, 0.0),
    ArcVertex(20.0, 5.0, 0.5),
    ArcVertex(20.0, 10.0, 0.0),
    ArcVertex(0.0, 10.0, 0.0),
)


def test_ray_through_an_arc_line_vertex_from_inside_resolves() -> None:
    assert _resolve(ARC_LINE_VERTEX, (5.0, 5.0), 4.0).soundhole.center == pytest.approx((5.0, 5.0))


@pytest.mark.parametrize("center", [(-10.0, 5.0), (30.0, 5.0)])
def test_ray_through_an_arc_line_vertex_from_outside_is_refused(center) -> None:
    assert _refused(ARC_LINE_VERTEX, center, 2.0) == "soundhole_outside"


def test_point_in_the_arc_bulge_resolves() -> None:
    # (20.5, 6.5) is right of the chord x = 20 but inside the arc: distance to the
    # arc center is hypot(2.375, 1.0) = 2.577 < 3.125, so clearance is 0.548 > 0.2.
    assert _resolve(ARC_LINE_VERTEX, (20.5, 6.5), 0.4).soundhole.center == pytest.approx((20.5, 6.5))


# --- 2. Self-intersection ---------------------------------------------------


# Unequal bow-tie: edges (0,10)-(40,0) and (40,40)-(0,0) cross at (8, 8).
# Lobes are 640 mm^2 CCW and 40 mm^2 CW, net +600: the old area check passed it.
BOWTIE = (
    ArcVertex(0.0, 10.0, 0.0),
    ArcVertex(40.0, 0.0, 0.0),
    ArcVertex(40.0, 40.0, 0.0),
    ArcVertex(0.0, 0.0, 0.0),
)
# 20 x 4 rectangle whose base bulges inward with sagitta 5 mm, through the top edge.
# Segment area 0.5*R^2*(theta - sin theta) with R = 12.5, theta = 4*atan(0.5): about 69.9,
# so net area is about +10.1 and the old area check passed it.
BULGE_THROUGH = (
    ArcVertex(0.0, 0.0, -0.5),
    ArcVertex(20.0, 0.0, 0.0),
    ArcVertex(20.0, 4.0, 0.0),
    ArcVertex(0.0, 4.0, 0.0),
)


@pytest.mark.parametrize(
    ("vertices", "expected_area"),
    [
        (BOWTIE, 600.0),
        (BULGE_THROUGH, 80.0 - 0.5 * 12.5 ** 2 * (4.0 * math.atan(0.5) - math.sin(4.0 * math.atan(0.5)))),
    ],
)
def test_crossing_outline_with_positive_net_area_is_refused(vertices, expected_area) -> None:
    assert _signed_area(vertices) == pytest.approx(expected_area)
    assert expected_area > 0.0  # the winding check alone would have accepted it
    assert _refused(vertices, (30.0, 20.0), 1.0) == "self_intersection"


def test_bowtie_reports_the_crossing_point() -> None:
    with pytest.raises(DatumContractError) as caught:
        require_simple_perimeter(_segments(BOWTIE))
    assert "(8.000, 8.000)" in str(caught.value)


def test_outline_touching_itself_at_one_point_is_refused() -> None:
    # A vertex of one lobe lands on a non-adjacent edge: (10, 0) lies on edge (0,0)-(20,0).
    touching = (
        ArcVertex(0.0, 0.0, 0.0),
        ArcVertex(20.0, 0.0, 0.0),
        ArcVertex(20.0, 20.0, 0.0),
        ArcVertex(15.0, 20.0, 0.0),
        ArcVertex(10.0, 0.0, 0.0),
        ArcVertex(5.0, 20.0, 0.0),
        ArcVertex(0.0, 20.0, 0.0),
    )
    assert _refused(touching, (2.0, 10.0), 1.0) == "self_intersection"


def test_circle_of_tangent_quarter_arcs_is_simple() -> None:
    """Control: adjacent arcs on one circle meet only at their shared vertices."""
    radius = 50.0
    circle = tuple(
        ArcVertex(radius * math.cos(k * math.pi / 2.0), radius * math.sin(k * math.pi / 2.0), QUARTER)
        for k in range(4)
    )
    resolved = _resolve(circle, (0.0, 0.0), 2.0 * radius - 1.0)
    assert len(resolved.perimeter.segments) == 4


def test_arc_rectangle_is_simple() -> None:
    """Control: the line/arc fixture the emission-gate tests rely on."""
    require_simple_perimeter(_segments(ARC_RECT))


def test_stored_j45_outline_is_simple() -> None:
    """The extracted outline itself passes, so the check does not block real geometry."""
    vertices = stored_j45_perimeter_candidate().vertices
    require_simple_perimeter(_segments(vertices))
    assert _signed_area(vertices) != 0.0


# --- 3. Closure is by construction ------------------------------------------


def test_segments_close_by_construction() -> None:
    resolved = _resolve(U_SHAPE, (25.0, 5.0), 4.0)
    segments = resolved.perimeter.segments
    assert segments[-1].end == segments[0].start
    for current, following in zip(segments, segments[1:]):
        assert current.end == following.start


def test_source_repeating_its_first_vertex_is_refused() -> None:
    repeated = U_SHAPE + (U_SHAPE[0],)
    assert _refused(repeated, (25.0, 5.0), 4.0) == "open_profile"


# --- 4. Router maps the refusal to 422 --------------------------------------


J45_GCODE_ROUTES = (
    "/api/cam/guitar/acoustic/j45/body/gcode",
    "/api/cam/guitar/acoustic/j45/soundhole/gcode",
    "/api/cam/guitar/acoustic/j45/binding/gcode",
)


@pytest.fixture
def readiness_lifted(monkeypatch):
    # The package re-exports the APIRouter under the module's name; import the module itself.
    module = importlib.import_module("app.routers.cam.guitar.acoustic_cam_router")
    monkeypatch.setattr(module, "_readiness_gate", lambda route_key: None)


def _with_cut_direction(route: str) -> dict:
    """Perimeter and binding require a direction. The soundhole does not.

    Every gcode route also requires an integer spindle speed. 12000 is a
    legal speed for these checks, which name no machine profile.
    """
    body: dict = {"machine": {"spindle_rpm": 12000}}
    if not route.endswith("/soundhole/gcode"):
        body["cut_direction"] = "climb"
    return body


@pytest.mark.parametrize("route", J45_GCODE_ROUTES)
def test_j45_refusal_is_422_when_readiness_is_lifted(client, readiness_lifted, route: str) -> None:
    response = client.post(route, params={"download": "false"}, json=_with_cut_direction(route))
    assert response.status_code == 422, response.text
    detail = response.json()["detail"]
    assert detail["code"] == "DATUM_CONTRACT_REFUSED"
    assert detail["datum_code"] == "provisional_evidence"


@pytest.mark.parametrize("route", [r.replace("/j45/", "/dreadnought/") for r in J45_GCODE_ROUTES])
def test_dreadnought_still_emits_when_readiness_is_lifted(client, readiness_lifted, route: str) -> None:
    """Control: the 422 comes from the J-45 datum refusal, not from the lifted gate."""
    response = client.post(route, params={"download": "false"}, json=_with_cut_direction(route))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["line_count"] > 0
    assert "M3 S12000" in body["gcode"]
