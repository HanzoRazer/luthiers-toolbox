"""POCKET-R1: adaptive_respace traces its input exactly, and the pocket is cleared.

Two parts:

1. ``adaptive_respace`` unit properties: every input vertex kept in order, every
   inserted point on the segment between two consecutive vertices (so no corner
   is cut), spacing never above ds_max, and tighter spacing where curvature is
   high.
2. Cut acceptance through ``plan()``, measured on the tool's actual path with
   ``tests/_pocket_cut_metrics.py``: percent of the pocket cleared and area cut
   outside the allowed region, 6 mm tool.

The six pocket G-code routes stay blocked (POCKET-GCODE-CONTAINMENT-001). R2b made
ring links retract unless proven clear. The island and U-shape cases still cut
outside through the offset rings themselves (island margin, arc tolerance); they
are strict expected failures until R2c. A rectangle with margin 0 and the minimum
fillet radius cuts outside through a separate defect in ``_fillet``, also
recorded as a strict expected failure.
"""
from __future__ import annotations

import math

import pytest

from _pocket_cut_metrics import (
    ISLAND_40_20_60_40,
    RECT_100x60,
    U_SHAPE,
    measure_cut,
)
from app.cam.adaptive_spiralizer_utils import adaptive_respace

TOOL = 6.0
OUTSIDE_TOL_MM2 = 1e-6


# ------------------------------------------------------------------ unit properties

def _on_segment(p, a, b, tol=1e-9):
    cross = (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])
    if abs(cross) > tol * max(1.0, math.dist(a, b)):
        return False
    dot = (p[0] - a[0]) * (b[0] - a[0]) + (p[1] - a[1]) * (b[1] - a[1])
    return -tol <= dot <= math.dist(a, b) ** 2 + tol


def _check_traces(pts, out):
    """Every input vertex appears in order; everything between lies on that segment."""
    assert out[0] == pts[0] and out[-1] == pts[-1]
    idx = [0]
    for v in pts[1:]:
        idx.append(out.index(v, idx[-1] + 1))
    for i0, i1 in zip(idx, idx[1:]):
        a, b = out[i0], out[i1]
        for p in out[i0 + 1:i1]:
            assert _on_segment(p, a, b), (p, a, b)


def _max_step(path):
    return max(math.dist(a, b) for a, b in zip(path, path[1:]))


SPIRAL_RING = [(0.0, 0.0), (50.0, 0.0), (50.0, 30.0), (0.0, 30.0), (0.0, 3.0),
               (47.0, 3.0), (47.0, 27.0), (3.0, 27.0)]


def test_every_vertex_kept_and_no_corner_cut():
    out = adaptive_respace(SPIRAL_RING, ds_min=0.8, ds_max=2.4, k_threshold=1 / 18)
    _check_traces(SPIRAL_RING, out)
    assert len(out) > 4 * len(SPIRAL_RING)


def test_spacing_never_exceeds_ds_max():
    out = adaptive_respace(SPIRAL_RING, ds_min=0.8, ds_max=2.4, k_threshold=1 / 18)
    assert _max_step(out) <= 2.4 + 1e-9


def test_path_length_is_unchanged():
    out = adaptive_respace(SPIRAL_RING, ds_min=0.8, ds_max=2.4, k_threshold=1 / 18)
    length = lambda p: sum(math.dist(a, b) for a, b in zip(p, p[1:]))  # noqa: E731
    assert length(out) == pytest.approx(length(SPIRAL_RING), abs=1e-9)


def test_spacing_tightens_where_curvature_is_high():
    """A 5 mm radius arc (k=0.2) gets ds_min spacing; a straight run gets ds_max."""
    arc = [(5 * math.cos(a), 5 * math.sin(a)) for a in [i * math.pi / 12 for i in range(13)]]
    straight = [(x * 10.0, 0.0) for x in range(6)]
    assert _max_step(adaptive_respace(arc, 0.5, 2.0, 0.05)) <= 0.5 + 1e-9
    assert _max_step(adaptive_respace(straight, 0.5, 2.0, 0.05)) == pytest.approx(2.0)


def test_short_segments_and_repeats():
    """Segments shorter than ds are kept whole; an exact repeat adds nothing."""
    pts = [(0.0, 0.0), (0.5, 0.0), (0.5, 0.0), (1.0, 0.0), (1.0, 1.0)]
    out = adaptive_respace(pts, 2.4, 2.4, 0.05)
    assert out == [(0.0, 0.0), (0.5, 0.0), (1.0, 0.0), (1.0, 1.0)]


def test_fewer_than_three_points_unchanged():
    assert adaptive_respace([(0.0, 0.0), (10.0, 0.0)], 0.5, 2.0, 0.05) == [(0.0, 0.0), (10.0, 0.0)]


# ------------------------------------------------------------------ metric controls

def test_outside_metric_detects_a_cut_into_the_wall():
    moves = [{"x": 50.0, "y": 30.0, "z": -1.0}, {"x": 110.0, "y": 30.0, "z": -1.0}]
    report = measure_cut(moves, RECT_100x60, (), TOOL)
    assert report.outside_mm2 == pytest.approx(10 * 6.0 + math.pi * 9 / 2, rel=1e-3)


def test_outside_metric_detects_a_cut_through_an_island():
    moves = [{"x": 30.0, "y": 30.0, "z": -1.0}, {"x": 70.0, "y": 30.0, "z": -1.0}]
    report = measure_cut(moves, RECT_100x60, (ISLAND_40_20_60_40,), TOOL)
    assert report.outside_mm2 == pytest.approx(20 * 6.0, rel=1e-3)


def test_moves_above_z0_are_not_cuts():
    moves = [{"x": 0.0, "y": 0.0, "z": 5.0}, {"x": 200.0, "y": 200.0, "z": 5.0}]
    assert measure_cut(moves, RECT_100x60, (), TOOL).cut_segments == 0


# ------------------------------------------------------------------ cut acceptance

def _plan_moves(boundary, islands=(), **overrides):
    from app.routers.adaptive.plan_router import plan
    from app.schemas.adaptive_schemas import PlanIn

    body = {"loops": [{"pts": boundary}] + [{"pts": i} for i in islands],
            "tool_d": TOOL, "stepover": 0.45, "stepdown": 2.0, "z_rough": -6.0,
            "feed_xy": 1200.0, "safe_z": 5.0}
    body.update(overrides)
    return plan(PlanIn(**body))["moves"]


R2C = (
    "POCKET-R2c: the offset rings cut into the {what} (island expanded without the "
    "margin; arc tolerance up to the smoothing value). Links retract since R2b; "
    "measured at R2b {cleared} cleared, {outside} mm2 cut outside. Remove this marker in R2c."
)

FILLET = (
    "adaptive_core_l2._fillet places its tangent points past the corner "
    "(p1 - n1*t instead of p1 + n1*t). With margin 0 the 0.5 mm overshoot "
    "reaches the wall: measured at R1 4.496 mm2 cut outside (main: 0.058 mm2, "
    "because the corner-cutting respace rarely kept a corner). Remove this "
    "marker in the repair that fixes _fillet."
)

CASES = [
    pytest.param(
        RECT_100x60, (), {}, id="rectangle_100x60",
        marks=pytest.mark.xfail(strict=True, raises=AssertionError, reason=(
            "POCKET-R3: ring closing edges are never cut. R2a removed the point-averaged "
            "mid-rings that had masked this: measured at R2a 94.35% cleared, 0 mm2 outside "
            "(rings closed: 97.22%). Remove this marker in R3."
        )),
    ),
    pytest.param(
        RECT_100x60, (), {"margin": 0.0, "corner_radius_min": 0.5},
        id="rectangle_margin0_fillet0.5",
        marks=pytest.mark.xfail(strict=True, raises=AssertionError, reason=FILLET),
    ),
    pytest.param(
        RECT_100x60, (ISLAND_40_20_60_40,), {}, id="rectangle_with_island",
        marks=pytest.mark.xfail(strict=True, raises=AssertionError, reason=R2C.format(
            what="island (40,20)-(60,40)", cleared="91.87%", outside="3.09")),
    ),
    pytest.param(
        U_SHAPE, (), {}, id="u_shape",
        marks=pytest.mark.xfail(strict=True, raises=AssertionError, reason=R2C.format(
            what="U's inner corners", cleared="92.31%", outside="0.55")),
    ),
]


@pytest.mark.parametrize("boundary, islands, overrides", CASES)
def test_pocket_is_cleared_with_nothing_cut_outside(boundary, islands, overrides):
    report = measure_cut(_plan_moves(boundary, islands, **overrides), boundary, islands, TOOL)
    assert report.outside_mm2 <= OUTSIDE_TOL_MM2, report.summary()
    assert report.percent_cleared >= 95.0, report.summary()
