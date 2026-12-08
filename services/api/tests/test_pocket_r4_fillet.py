"""POCKET-R4: corner fillets stay on the legs of the corner.

``_fillet`` placed its tangent points at ``p1 - n*t``, where ``n`` points from
the corner back along each leg, so both points landed past the corner: a
right angle at (10, 0) got (11, 0) and (10, -1) instead of (9, 0) and (10, 1).
The planned path overshot every filleted corner; with margin 0 and a 0.5 mm
fillet the rectangle cut 6.70 mm2 outside, and at stepover 0.6-0.7 with the
default margin 4.47-6.70 mm2.

``inject_min_fillet`` also wrapped round an open path, filleting its first and
last points against each other, and gave a zero-length leg a direction.

Owner ruling (2026-12-08): the 99.9% reachable-area limit holds for every
accepted corner_radius_min. A fillet skips wood the sharp corner would cut;
it is kept only where another pass cuts that wood (``FilletGuard``), so the
result does not depend on point spacing.
"""
from __future__ import annotations

import math

import pytest

from _pocket_cut_metrics import ISLAND_40_20_60_40, RECT_100x60, U_SHAPE, measure_cut
from app.cam.adaptive_core_l2 import _fillet, inject_min_fillet
from app.cam.pocket_fillet_guard import FilletGuard

TOOL = 6.0


class _AllowAll:
    """Guard stub for geometry-only checks of inject_min_fillet."""

    def allows(self, *args):
        return True


def _on_segment(p, a, b, tol=1e-9):
    cross = (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])
    dot = (p[0] - a[0]) * (b[0] - a[0]) + (p[1] - a[1]) * (b[1] - a[1])
    return abs(cross) <= tol and -tol <= dot <= math.dist(a, b) ** 2 + tol


@pytest.mark.parametrize("p0, p1, p2", [
    ((0.0, 0.0), (10.0, 0.0), (10.0, 10.0)),    # left 90
    ((0.0, 0.0), (10.0, 0.0), (10.0, -10.0)),   # right 90
    ((0.0, 0.0), (10.0, 0.0), (3.0, 6.0)),      # sharp
    ((0.0, 0.0), (10.0, 0.0), (20.0, 4.0)),     # shallow
])
@pytest.mark.parametrize("R", [0.5, 1.0, 2.0])
def test_tangent_points_lie_on_the_legs_and_the_arc_is_tangent(p0, p1, p2, R):
    result = _fillet(p0, p1, p2, R)
    a = math.atan2(p0[1] - p1[1], p0[0] - p1[0]) - math.atan2(p2[1] - p1[1], p2[0] - p1[0])
    interior = abs(math.remainder(a, 2 * math.pi))
    t_needed = R / math.tan(interior / 2)
    if t_needed > 0.45 * min(math.dist(p0, p1), math.dist(p2, p1)):
        assert result is None, "a fillet that does not fit its legs must be refused"
        return
    arc, t1, t2 = result
    assert _on_segment(t1, p1, p0), f"t1 {t1} not on leg {p1}->{p0}"
    assert _on_segment(t2, p1, p2), f"t2 {t2} not on leg {p1}->{p2}"
    assert math.dist(t1, p1) == pytest.approx(math.dist(t2, p1))
    c = (arc["cx"], arc["cy"])
    assert math.dist(c, t1) == pytest.approx(R) and math.dist(c, t2) == pytest.approx(R)


def test_open_path_endpoints_are_kept_and_not_filleted():
    path = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]
    mixed, overlays = inject_min_fillet(path, 1.0, _AllowAll())
    assert mixed[0] == path[0] and mixed[-1] == path[-1]
    assert [o["at"] for o in overlays] == [[10.0, 0.0], [10.0, 10.0]]


def test_zero_length_leg_is_not_filleted():
    path = [(0.0, 0.0), (10.0, 0.0), (10.0, 0.0), (10.0, 10.0)]
    mixed, overlays = inject_min_fillet(path, 1.0, _AllowAll())
    assert overlays == [] and mixed == path


@pytest.mark.parametrize("stepover", [0.45, 0.7])
@pytest.mark.parametrize("margin, radius", [(0.0, 0.5), (0.0, 1.0), (0.5, 0.5), (0.5, 1.0), (0.5, 2.0)])
@pytest.mark.parametrize("boundary, islands", [
    pytest.param(RECT_100x60, [], id="rectangle"),
    pytest.param(RECT_100x60, [ISLAND_40_20_60_40], id="island"),
    pytest.param(U_SHAPE, [], id="u_shape"),
])
def test_filleted_plan_cuts_nothing_outside(boundary, islands, margin, radius, stepover):
    from app.routers.adaptive.plan_router import plan
    from app.schemas.adaptive_schemas import PlanIn

    body = {"loops": [{"pts": boundary}] + [{"pts": i} for i in islands], "tool_d": TOOL,
            "stepover": stepover, "margin": margin, "corner_radius_min": radius, "stepdown": 2.0,
            "z_rough": -2.0, "feed_xy": 1200.0, "safe_z": 5.0}
    report = measure_cut(plan(PlanIn(**body))["moves"], boundary, islands, TOOL, margin=margin)
    assert report.outside_mm2 <= 1e-6, report.summary()


def test_without_a_guard_every_corner_stays_sharp():
    path = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]
    assert inject_min_fillet(path, 1.0) == (path, [])


def _dense(corners, step=1.0):
    """A closed polyline through ``corners`` with points every ``step`` mm, like a respaced path."""
    out = []
    for a, b in zip(corners, corners[1:]):
        n = max(1, int(math.dist(a, b) / step))
        out.extend((a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n) for k in range(n))
    return out + [corners[-1]]


def test_guard_refuses_a_wall_ring_corner_and_allows_one_another_pass_covers():
    ring = _dense([(3.5, 3.5), (96.5, 3.5), (96.5, 56.5), (3.5, 56.5), (3.5, 3.5)])
    i = ring.index((96.5, 3.5))
    corner = (ring[i - 1], ring[i], ring[i + 1])
    arc, t1, t2 = _fillet(*corner, 0.4)
    assert not FilletGuard(ring, TOOL / 2).allows(*corner, arc, t1, t2), "nothing else cuts the wall corner"
    outer = _dense([(1.0, 1.0), (99.0, 1.0), (99.0, 59.0), (1.0, 59.0), (1.0, 1.0)])
    covered = FilletGuard(outer + [None] + ring, TOOL / 2)
    assert covered.allows(*corner, arc, t1, t2), "the outer pass cuts what the fillet skips"


@pytest.mark.parametrize("spacing", [0.5, 1.0, 2.0])
@pytest.mark.parametrize("radius", [0.5, 1.0, 2.0, 5.0])
@pytest.mark.parametrize("stepover", [0.45, 0.7])
@pytest.mark.parametrize("boundary, islands", [
    pytest.param(RECT_100x60, [], id="rectangle"),
    pytest.param(RECT_100x60, [ISLAND_40_20_60_40], id="island"),
    pytest.param(U_SHAPE, [], id="u_shape"),
])
def test_coverage_holds_for_every_radius_at_any_point_spacing(monkeypatch, boundary, islands, stepover, radius, spacing):
    """Point spacing (adaptive_respace ds scaled 0.5x-2x) must not change the cut."""
    import app.cam.adaptive_core_l2 as l2
    from app.routers.adaptive.plan_router import plan
    from app.schemas.adaptive_schemas import PlanIn

    respace = l2.adaptive_respace
    monkeypatch.setattr(l2, "adaptive_respace",
                        lambda p, ds_min, ds_max, **kw: respace(p, ds_min * spacing, ds_max * spacing, **kw))
    body = {"loops": [{"pts": boundary}] + [{"pts": i} for i in islands], "tool_d": TOOL,
            "stepover": stepover, "margin": 0.5, "corner_radius_min": radius, "stepdown": 2.0,
            "z_rough": -2.0, "feed_xy": 1200.0, "safe_z": 5.0}
    report = measure_cut(plan(PlanIn(**body))["moves"], boundary, islands, TOOL, margin=0.5)
    assert report.outside_mm2 <= 1e-6, report.summary()
    assert report.percent_reachable_cleared >= 99.9, report.summary()
