"""POCKET-R3c: no uncut ridge at any accepted stepover (0.3-0.7).

Each ring cuts within the tool radius r of itself; the next ring is one step s
further in. With s > r (stepover above 0.5), or where the next inset ends
early, a core deeper than r and farther than r from the next level was never
cut: a 60 x 15 pocket at stepover 0.7 cleared 88.4% of its reachable area,
an L-shape 97.1%. ``build_offset_stacks_robust`` now feeds that core back into
the ring loop as its own region.

Reachable area = the original pocket inset by tool radius + margin, then
expanded by tool radius (``_pocket_cut_metrics.reachable_region``).
"""
from __future__ import annotations

import pytest

from _pocket_cut_metrics import ISLAND_40_20_60_40, RECT_100x60, U_SHAPE, measure_cut
from app.cam.adaptive_core_l1 import MAX_STEPOVER, MIN_STEPOVER, plan_adaptive_l1, to_toolpath

TOOL, MARGIN, REACH_PCT = 6.0, 0.5, 99.9
STEPOVERS = [0.3, 0.45, 0.5, 0.55, 0.6, 0.65, 0.7]
POCKETS = [
    pytest.param([(0.0, 0.0), (60.0, 0.0), (60.0, 15.0), (0.0, 15.0)], [], id="60x15"),
    pytest.param([(0.0, 0.0), (60.0, 0.0), (60.0, 20.0), (0.0, 20.0)], [], id="60x20"),
    pytest.param([(0.0, 0.0), (70.0, 0.0), (70.0, 14.0), (14.0, 14.0), (14.0, 50.0), (0.0, 50.0)], [], id="L"),
    pytest.param([(0.0, 0.0), (90.0, 0.0), (90.0, 18.0)], [], id="wedge"),
    pytest.param(RECT_100x60, [], id="rectangle"),
    pytest.param(RECT_100x60, [ISLAND_40_20_60_40], id="island"),
    pytest.param(U_SHAPE, [], id="u_shape"),
]


def test_stepovers_span_the_accepted_range():
    assert STEPOVERS[0] == MIN_STEPOVER and STEPOVERS[-1] == MAX_STEPOVER


@pytest.mark.parametrize("stepover", STEPOVERS)
@pytest.mark.parametrize("boundary, islands", POCKETS)
def test_l1_clears_the_reachable_area_at_every_stepover(boundary, islands, stepover):
    path = plan_adaptive_l1([boundary, *islands], TOOL, stepover, 2.0, MARGIN, "Spiral", 0.5, climb=True)
    report = measure_cut(to_toolpath(path, 1200.0, -2.0, 5.0, feed_z=300.0), boundary, islands, TOOL, margin=MARGIN)
    assert report.outside_mm2 <= 1e-6, report.summary()
    assert report.percent_reachable_cleared >= REACH_PCT, report.summary()


@pytest.mark.parametrize("stepover", [0.55, 0.7])
@pytest.mark.parametrize("boundary, islands", POCKETS[:3])
def test_l2_clears_the_reachable_area_above_half_stepover(boundary, islands, stepover):
    """L.2 builds the same rings. (Its cut outside at stepover >= 0.6 is _fillet: R4.)"""
    from app.routers.adaptive.plan_router import plan
    from app.schemas.adaptive_schemas import PlanIn

    body = {"loops": [{"pts": boundary}] + [{"pts": i} for i in islands], "tool_d": TOOL,
            "stepover": stepover, "margin": MARGIN, "stepdown": 2.0, "z_rough": -2.0,
            "feed_xy": 1200.0, "safe_z": 5.0}
    report = measure_cut(plan(PlanIn(**body))["moves"], boundary, islands, TOOL, margin=MARGIN)
    assert report.percent_reachable_cleared >= REACH_PCT, report.summary()
