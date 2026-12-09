"""POCKET-R3b: the reference pockets reach 99.9% of the reachable area.

Reachable area = the original pocket inset by tool radius + margin, then
expanded by tool radius (``_pocket_cut_metrics.reachable_region``), not the
planner's own rings. With the R2c ring arc tolerance of 0.005 mm the
clearance allowance (worst-case chord deviation, about 0.011 mm) left the
U-shape at 99.893%. OFFSET_ARC_TOL_MM = 0.001 brings the allowance to about
0.002 mm.
"""
from __future__ import annotations

import pytest
from shapely.geometry import Polygon

from _pocket_cut_metrics import ISLAND_40_20_60_40, RECT_100x60, U_SHAPE, measure_cut, reachable_region
from app.cam.adaptive_core_l1 import plan_adaptive_l1, to_toolpath

TOOL, STEPOVER, MARGIN = 6.0, 0.45, 0.5
REACH_PCT = 99.9
POCKETS = [
    pytest.param(RECT_100x60, [], id="rectangle"),
    pytest.param(RECT_100x60, [ISLAND_40_20_60_40], id="island"),
    pytest.param(U_SHAPE, [], id="u_shape"),
]


def _l2(boundary, islands):
    from app.routers.adaptive.plan_router import plan
    from app.schemas.adaptive_schemas import PlanIn

    body = {"loops": [{"pts": boundary}] + [{"pts": i} for i in islands], "tool_d": TOOL,
            "stepover": STEPOVER, "margin": MARGIN, "stepdown": 2.0, "z_rough": -2.0,
            "feed_xy": 1200.0, "safe_z": 5.0}
    return plan(PlanIn(**body))["moves"]


def _l1(boundary, islands):
    path = plan_adaptive_l1([boundary, *islands], TOOL, STEPOVER, 2.0, MARGIN, "Spiral", 0.5, climb=True)
    return to_toolpath(path, 1200.0, -2.0, 5.0, feed_z=300.0)


@pytest.mark.parametrize("planner", [_l1, _l2], ids=["L1", "L2"])
@pytest.mark.parametrize("boundary, islands", POCKETS)
def test_reachable_area_is_cleared_with_nothing_outside(planner, boundary, islands):
    report = measure_cut(planner(boundary, islands), boundary, islands, TOOL, margin=MARGIN)
    assert report.outside_mm2 <= 1e-6, report.summary()
    assert report.percent_reachable_cleared >= REACH_PCT, report.summary()


def test_reachable_region_of_a_rectangle():
    """100 x 60, r 3, margin 0.5: inset to 93 x 53, expand by 3 with round corners."""
    reach = reachable_region(RECT_100x60, [], TOOL, MARGIN)
    inner = Polygon([(3.5, 3.5), (96.5, 3.5), (96.5, 56.5), (3.5, 56.5)])
    expected = inner.buffer(3.0, quad_segs=32).area
    assert reach.area == pytest.approx(expected, rel=1e-9)
    assert reach.area < 99 * 59
