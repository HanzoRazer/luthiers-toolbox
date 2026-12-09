"""POCKET-R7c: strategy and climb change the cut (handoff step 7c).

Reproduced: /plan gave identical moves for Spiral and Lanes, and for climb
True and False. plan_adaptive_l2 never looked at ``strategy`` and no planner
looked at ``climb``.

Rings come out climb (outer counter-clockwise, rings round islands clockwise,
clockwise spindle); conventional reverses every ring. Lanes cuts each ring
from its own start, with the same code in L.1 and L.2.
"""
from __future__ import annotations

import pytest

from _pocket_cut_metrics import RECT_100x60, measure_cut

TOOL = 6.0
MARGIN = 0.5
OUTER = [(0.0, 0.0), (120.0, 0.0), (120.0, 80.0), (0.0, 80.0)]
ISLAND = [(40.0, 20.0), (80.0, 20.0), (80.0, 60.0), (40.0, 60.0)]


def _plan(loops, **kw):
    from app.routers.adaptive.plan_router import plan
    from app.schemas.adaptive_schemas import PlanIn

    body = {"loops": [{"pts": l} for l in loops], "tool_d": TOOL, "stepover": 0.45, "margin": MARGIN,
            "z_rough": -2.0, "stepdown": 2.0, **kw}
    return plan(PlanIn(**body))["moves"]


def _runs(moves):
    """XY points of each cutting run (between a plunge and the next retract)."""
    runs, cur = [], None
    for m in moves:
        if m.get("code") == "G1" and "x" not in m and (m.get("z") or 0) < 0:
            cur = []
            runs.append(cur)
        elif m.get("code") == "G0":
            cur = None
        elif cur is not None and "x" in m:
            cur.append((m["x"], m["y"]))
    return [r for r in runs if len(r) > 2]


def _signed_area(pts):
    return 0.5 * sum(pts[i][0] * pts[(i + 1) % len(pts)][1] - pts[(i + 1) % len(pts)][0] * pts[i][1]
                     for i in range(len(pts)))


def test_lanes_and_spiral_differ():
    # On a plain rectangle the two coincide (each ring's own start is also the
    # nearest point to the last ring's end), so use the island pocket.
    assert _plan([OUTER, ISLAND], strategy="Lanes") != _plan([OUTER, ISLAND], strategy="Spiral")


def test_climb_and_conventional_differ():
    assert _plan([RECT_100x60], climb=False) != _plan([RECT_100x60], climb=True)


@pytest.mark.parametrize("strategy", ["Spiral", "Lanes"])
def test_open_pocket_rings_turn_ccw_for_climb_and_cw_for_conventional(strategy):
    climb = _runs(_plan([RECT_100x60], strategy=strategy, climb=True))
    conv = _runs(_plan([RECT_100x60], strategy=strategy, climb=False))
    assert climb and conv
    assert all(_signed_area(r) > 0 for r in climb), [round(_signed_area(r)) for r in climb]
    assert all(_signed_area(r) < 0 for r in conv), [round(_signed_area(r)) for r in conv]


def test_lanes_starts_every_ring_at_its_own_first_point():
    """L.1 and L.2 share lanes_from_rings; with no safe link each ring is its own run."""
    from app.cam.adaptive_core_l1 import build_offset_stacks_robust, plan_adaptive_l1
    from app.cam.pocket_links import split_runs

    rings = build_offset_stacks_robust(OUTER, [ISLAND], tool_d=TOOL, stepover=0.45, margin=MARGIN)
    path = plan_adaptive_l1([OUTER, ISLAND], TOOL, 0.45, 2.0, MARGIN, "Lanes", 0.5, climb=True)
    starts = [run[0] for run in split_runs(path)]
    ring_starts = {tuple(r[0]) for r in rings}
    assert starts and all(tuple(s) in ring_starts for s in starts), "a Lanes run began mid-ring"


@pytest.mark.parametrize("strategy, climb", [("Spiral", True), ("Spiral", False), ("Lanes", True), ("Lanes", False)])
def test_every_mode_stays_inside_and_clears_the_island_pocket(strategy, climb):
    report = measure_cut(_plan([OUTER, ISLAND], strategy=strategy, climb=climb), OUTER, [ISLAND], TOOL, margin=MARGIN)
    assert report.outside_mm2 <= 0.05, report.summary()
    assert report.percent_reachable_cleared >= 99.9, report.summary()


def test_planners_require_climb():
    from app.cam.adaptive_core_l1 import plan_adaptive_l1
    from app.cam.adaptive_core_l2 import plan_adaptive_l2

    with pytest.raises(TypeError, match="climb"):
        plan_adaptive_l1([OUTER], TOOL, 0.45, 2.0, MARGIN, "Spiral", 0.5)  # type: ignore[call-arg]
    with pytest.raises(TypeError, match="climb"):
        plan_adaptive_l2([OUTER], TOOL, 0.45, 2.0, MARGIN, "Spiral", 1.0, 1200.0, 60.0)  # type: ignore[call-arg]
