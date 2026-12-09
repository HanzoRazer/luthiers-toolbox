"""POCKET-R3: every offset ring is cut all the way round, closing edge included.

Rings are closed polygons stored without a repeated first point. Both linkers
emitted each ring from its start vertex to its last vertex and moved on, so
the closing edge (last vertex back to the first) was never cut: L.1
``spiralize_linked``, L.1 Lanes and L.2 ``true_spiral_from_rings``. On the
100 x 60 rectangle that left strips up to 53 mm long uncut.

The test takes the rings the planner builds and checks that the midpoint of
every ring edge, closing edge included, lies on a cutting move.
"""
from __future__ import annotations

import pytest
from shapely.geometry import LineString, MultiLineString, Point

from _pocket_cut_metrics import ISLAND_40_20_60_40, RECT_100x60, U_SHAPE, cutting_segments
from app.cam.adaptive_core_l1 import build_offset_stacks_robust, plan_adaptive_l1, to_toolpath

TOOL, STEPOVER, MARGIN = 6.0, 0.45, 0.5
POCKETS = [
    pytest.param(RECT_100x60, [], id="rectangle"),
    pytest.param(RECT_100x60, [ISLAND_40_20_60_40], id="island"),
    pytest.param(U_SHAPE, [], id="u_shape"),
]


def _l1(boundary, islands, strategy):
    path = plan_adaptive_l1([boundary, *islands], TOOL, STEPOVER, 2.0, MARGIN, strategy, 0.8, climb=True)
    return to_toolpath(path, 1200.0, -2.0, 5.0, feed_z=300.0)


def _l2(boundary, islands, strategy):
    from app.routers.adaptive.plan_router import plan
    from app.schemas.adaptive_schemas import PlanIn

    body = {"loops": [{"pts": boundary}] + [{"pts": i} for i in islands], "tool_d": TOOL,
            "stepover": STEPOVER, "margin": MARGIN, "stepdown": 2.0, "z_rough": -2.0,
            "feed_xy": 1200.0, "safe_z": 5.0, "strategy": strategy, "smoothing": 0.8}
    return plan(PlanIn(**body))["moves"]


PLANNERS = [
    pytest.param(_l1, "Spiral", id="L1-spiral"),
    pytest.param(_l1, "Lanes", id="L1-lanes"),
    pytest.param(_l2, "Spiral", id="L2-spiral"),
]


@pytest.mark.parametrize("planner, strategy", PLANNERS)
@pytest.mark.parametrize("boundary, islands", POCKETS)
def test_every_ring_edge_is_cut_including_the_closing_edge(planner, strategy, boundary, islands):
    cut = MultiLineString([list(s) for s in cutting_segments(planner(boundary, islands, strategy)) if s[0] != s[1]])
    rings = build_offset_stacks_robust(boundary, islands, TOOL, STEPOVER, MARGIN, arc_tolerance_mm=0.8)
    missed = []
    for k, ring in enumerate(rings):
        for a, b in zip(ring, ring[1:] + ring[:1]):
            if LineString([a, b]).length < 1.0:
                continue  # short edges may sit under a corner fillet
            mid = Point((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
            if cut.distance(mid) > 1e-6:
                missed.append((k, a, b))
    assert not missed, f"{len(missed)} ring edges not cut, first: {missed[0]}"
