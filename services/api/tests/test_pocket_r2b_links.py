"""POCKET-R2b: ring-to-ring links are cut only when proven clear; otherwise retract.

Both planners joined each offset ring to the next with a straight cut at depth:
L.2 ``true_spiral_from_rings`` (the /adaptive routes), L.1 ``spiralize_linked``
and L.1 Lanes, which flattened every ring into one continuous cut although its
comment promised retracts (pocketing intent, inlay, blueprint, kernel). On an
island pocket those cuts cross the island; on a U-shape they cross the notch.

The test compares what the planned moves cut outside the pocket with what the
offset rings alone cut outside (ring outlines are R2c). Links must add nothing.
Every rapid must run at safe Z.
"""
from __future__ import annotations

import pytest
from shapely.geometry import LineString
from shapely.ops import unary_union

from _pocket_cut_metrics import ISLAND_40_20_60_40, RECT_100x60, U_SHAPE, allowed_region, measure_cut
from app.cam.adaptive_core_l1 import build_offset_stacks_robust, plan_adaptive_l1, to_toolpath
from app.cam.pocket_links import BREAK, LinkClearance, join_runs, split_runs

TOOL, STEPOVER, MARGIN, SAFE_Z = 6.0, 0.45, 0.5, 5.0
POCKETS = [
    pytest.param(RECT_100x60, [], id="rectangle"),
    pytest.param(RECT_100x60, [ISLAND_40_20_60_40], id="island"),
    pytest.param(U_SHAPE, [], id="u_shape"),
]


def _rings_outside(boundary, islands, arc_tol):
    rings = build_offset_stacks_robust(boundary, islands, TOOL, STEPOVER, MARGIN, arc_tolerance_mm=arc_tol)
    swept = unary_union([LineString(list(r) + [r[0]]).buffer(TOOL / 2, quad_segs=32) for r in rings])
    return swept.difference(allowed_region(boundary, islands)).area


def _l1_moves(boundary, islands, strategy):
    path = plan_adaptive_l1([boundary, *islands], TOOL, STEPOVER, 2.0, MARGIN, strategy, 0.8, climb=True)
    return to_toolpath(path, 1200.0, -2.0, SAFE_Z, feed_z=300.0)


def _l2_moves(boundary, islands, strategy):
    from app.routers.adaptive.plan_router import plan
    from app.schemas.adaptive_schemas import PlanIn

    body = {"loops": [{"pts": boundary}] + [{"pts": i} for i in islands], "tool_d": TOOL,
            "stepover": STEPOVER, "margin": MARGIN, "stepdown": 2.0, "z_rough": -2.0,
            "feed_xy": 1200.0, "safe_z": SAFE_Z, "strategy": strategy, "smoothing": 0.8}
    return plan(PlanIn(**body))["moves"]


PLANNERS = [
    pytest.param(_l1_moves, "Spiral", id="L1-spiral"),
    pytest.param(_l1_moves, "Lanes", id="L1-lanes"),
    pytest.param(_l2_moves, "Spiral", id="L2-spiral"),
    pytest.param(_l2_moves, "Lanes", id="L2-lanes"),
]


@pytest.mark.parametrize("planner, strategy", PLANNERS)
@pytest.mark.parametrize("boundary, islands", POCKETS)
def test_links_add_no_cut_outside(planner, strategy, boundary, islands):
    report = measure_cut(planner(boundary, islands, strategy), boundary, islands, TOOL)
    assert report.outside_mm2 <= _rings_outside(boundary, islands, 0.8) + 1e-3, report.summary()


@pytest.mark.parametrize("planner, strategy", PLANNERS)
@pytest.mark.parametrize("boundary, islands", POCKETS)
def test_every_rapid_runs_at_safe_z(planner, strategy, boundary, islands):
    z = None
    for m in planner(boundary, islands, strategy):
        if m.get("code") == "G0" and ("x" in m or "y" in m):
            assert z == SAFE_Z, f"rapid at Z={z}: {m}"
        z = m.get("z", z)


def test_clearance_rejects_a_cut_through_an_island_and_accepts_open_floor():
    clear = LinkClearance(RECT_100x60, [ISLAND_40_20_60_40], TOOL / 2 + MARGIN)
    assert not clear.is_clear((30.0, 30.0), (70.0, 30.0))
    assert not clear.is_clear((50.0, 10.0), (50.0, 50.0))
    assert clear.is_clear((10.0, 10.0), (10.0, 50.0))
    assert not clear.is_clear((1.0, 10.0), (1.0, 50.0)), "too close to the wall"


def test_split_and_join_runs_round_trip():
    path = [(0, 0), (1, 0), BREAK, (5, 5), BREAK, BREAK, (6, 6), (7, 7)]
    runs = split_runs(path)
    assert runs == [[(0, 0), (1, 0)], [(5, 5)], [(6, 6), (7, 7)]]
    assert join_runs(runs) == [(0, 0), (1, 0), BREAK, (5, 5), BREAK, (6, 6), (7, 7)]


def test_to_toolpath_retracts_rapids_and_replunges_at_a_break():
    moves = to_toolpath([(0.0, 0.0), (10.0, 0.0), BREAK, (50.0, 50.0), (60.0, 50.0)], 1200.0, -2.0, SAFE_Z, feed_z=300.0)
    codes = [(m["code"], {k: m[k] for k in ("x", "y", "z") if k in m}) for m in moves]
    i = codes.index(("G0", {"x": 50.0, "y": 50.0}))
    assert codes[i - 1] == ("G0", {"z": SAFE_Z})
    assert codes[i + 1][0] == "G1" and codes[i + 1][1] == {"z": -2.0}
