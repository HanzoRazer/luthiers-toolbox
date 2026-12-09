"""POCKET-R2c: every offset ring keeps tool radius + margin from every wall.

Two faults in ``build_offset_stacks_robust``, used by both planners (L.1 and L.2):

1. Islands were expanded by the tool radius only, without the margin.
2. Round joins are chords whose vertices lie on the true offset arc, so every
   chord sits inside it, closer to the wall. ``smoothing`` (0.05-1.0 mm) was
   passed as the arc tolerance, and Clipper can draw one chord across a whole
   90 degree corner: at 0.8 mm the expanded island became an octagon 1.26 mm
   too close.

The test measures each ring's exact distance to the boundary and the islands,
and what the planned moves cut outside the pocket.
"""
from __future__ import annotations

import math

import pytest
from shapely.geometry import LineString

from _pocket_cut_metrics import ISLAND_40_20_60_40, RECT_100x60, U_SHAPE, allowed_region, measure_cut
from app.cam.adaptive_core_l1 import build_offset_stacks_robust, plan_adaptive_l1, to_toolpath

TOOL, STEPOVER = 6.0, 0.45
POCKETS = [
    pytest.param(RECT_100x60, [], id="rectangle"),
    pytest.param(RECT_100x60, [ISLAND_40_20_60_40], id="island"),
    pytest.param(U_SHAPE, [], id="u_shape"),
]


def _closed(ring):
    return LineString(list(ring) + [ring[0]])


@pytest.mark.parametrize("margin", [0.0, 0.5])
@pytest.mark.parametrize("smoothing", [0.05, 0.3, 0.8, 1.0])
@pytest.mark.parametrize("boundary, islands", POCKETS)
def test_every_ring_keeps_radius_plus_margin_from_every_wall(boundary, islands, smoothing, margin):
    allowed = allowed_region(boundary, islands)
    need = TOOL / 2 + margin
    rings = build_offset_stacks_robust(boundary, islands, TOOL, STEPOVER, margin, arc_tolerance_mm=smoothing)
    assert rings
    for ring in rings:
        line = _closed(ring)
        assert allowed.contains(line), "ring leaves the pocket"
        assert line.distance(allowed.boundary) >= need - 1e-9, (
            f"ring {line.distance(allowed.boundary):.4f} mm from a wall, need {need}")


@pytest.mark.parametrize("margin", [0.0, 0.5])
@pytest.mark.parametrize("boundary, islands", POCKETS)
def test_first_ring_still_hugs_the_wall(boundary, islands, margin):
    """The safety allowance is small: the outermost ring stays within 0.02 mm of radius + margin."""
    allowed = allowed_region(boundary, islands)
    rings = build_offset_stacks_robust(boundary, islands, TOOL, STEPOVER, margin, arc_tolerance_mm=0.8)
    nearest = min(_closed(r).distance(allowed.boundary) for r in rings)
    assert nearest <= TOOL / 2 + margin + 0.02


@pytest.mark.parametrize("strategy", ["Spiral", "Lanes"])
@pytest.mark.parametrize("boundary, islands", POCKETS)
def test_l1_cuts_nothing_outside(boundary, islands, strategy):
    path = plan_adaptive_l1([boundary, *islands], TOOL, STEPOVER, 2.0, 0.5, strategy, 0.8, climb=True)
    report = measure_cut(to_toolpath(path, 1200.0, -2.0, 5.0, feed_z=300.0), boundary, islands, TOOL)
    assert report.outside_mm2 <= 1e-6, report.summary()


@pytest.mark.parametrize("strategy", ["Spiral", "Lanes"])
@pytest.mark.parametrize("boundary, islands", POCKETS)
def test_l2_cuts_nothing_outside(boundary, islands, strategy):
    from app.routers.adaptive.plan_router import plan
    from app.schemas.adaptive_schemas import PlanIn

    body = {"loops": [{"pts": boundary}] + [{"pts": i} for i in islands], "tool_d": TOOL,
            "stepover": STEPOVER, "margin": 0.5, "stepdown": 2.0, "z_rough": -2.0,
            "feed_xy": 1200.0, "safe_z": 5.0, "strategy": strategy, "smoothing": 0.8}
    report = measure_cut(plan(PlanIn(**body))["moves"], boundary, islands, TOOL)
    assert report.outside_mm2 <= 1e-6, report.summary()


@pytest.mark.parametrize("delta", [0.5, 3.5, 30.0])
@pytest.mark.parametrize("tol", [0.001, 0.005, 0.2, 0.8])
@pytest.mark.parametrize("corner_deg", [30, 60, 90, 120, 150])
def test_round_join_deviation_bounds_clipper_output(delta, tol, corner_deg):
    """Expand a wedge with Clipper; no output point is closer than delta - bound."""
    import pyclipper
    from shapely.geometry import Polygon

    from app.cam.adaptive_core_l1 import SCALE, _round_join_deviation

    a = math.radians(corner_deg)
    wedge = [(0.0, 0.0), (50.0, 0.0), (50.0 * math.cos(a), 50.0 * math.sin(a))]
    co = pyclipper.PyclipperOffset(2.0, tol * SCALE)
    co.AddPath([(round(x * SCALE), round(y * SCALE)) for x, y in wedge], pyclipper.JT_ROUND,
               pyclipper.ET_CLOSEDPOLYGON)
    out = [[(x / SCALE, y / SCALE) for x, y in p] for p in co.Execute(delta * SCALE)]
    nearest = min(_closed(p).distance(Polygon(wedge).exterior) for p in out)
    assert nearest >= delta - _round_join_deviation(delta, tol)
