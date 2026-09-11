"""
INV-037 P1-R6-U — winding-independent acoustic profile / binding offset (XFER-037-02).

Owner contract (2026-09-11): outline -> determine winding -> normalise to a canonical
winding -> operation INSIDE | OUTSIDE -> offset -> VERIFY containment. An OUTSIDE offset
contains the source profile, an INSIDE offset is contained by it; a failed check is an
error. The input winding never decides the side. G-code changes only where the old
output was on the wrong side; a style that was already on the right side stays identical.

No coordinates are golden-filed: every assertion is a geometric relationship with the
outline the generator itself serves, or an identity with the pre-R6 construction
re-derived below for the one style (j45) that was already on the right side.
"""

from __future__ import annotations

import dataclasses
import math
import re

import pytest

from app.generators.acoustic_body_generator import (
    AcousticBodyGenerator,
    AcousticBodyStyle,
    OffsetContainmentError,
    OffsetSide,
    offset_closed_profile,
    verify_offset_containment,
)

STYLES = [s.value for s in AcousticBodyStyle]
TOOL_D = 6.35          # generate_perimeter_gcode default
BINDING_TOOL_D = 2.0   # generate_binding_channel_gcode default
GCODE_TOL = 1e-3       # G-code coordinates are written to 3 dp

# Owner decision pending: the averaged-normal vertex offset (unchanged by R6-U so that
# right-side output stays identical) sits r*cos(theta/2) from the edges at a convex
# corner of turning angle theta, not r. Criteria that need the full tool radius at every
# corner cannot pass without changing j45's right-side G-code.
CORNER_JOIN_PENDING = (
    "Averaged-normal corner join under-offsets convex corners by r*(1-cos(theta/2)) "
    "(dreadnought 90 deg corners: 2.25 mm for r 3.175). Fixing it changes j45's right-side "
    "G-code, which the 2026-09-11 ruling keeps identical; needs an owner decision."
)


def _signed_area(p):
    return 0.5 * sum(p[i][0] * p[(i + 1) % len(p)][1] - p[(i + 1) % len(p)][0] * p[i][1] for i in range(len(p)))


def _inside(pt, poly):
    x, y = pt
    c = False
    for i in range(len(poly)):
        (x1, y1), (x2, y2) = poly[i], poly[(i + 1) % len(poly)]
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            c = not c
    return c


def _seg_dist(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    l2 = dx * dx + dy * dy
    t = 0.0 if l2 == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / l2))
    return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)


def _clearance(path, poly):
    """Minimum distance between a closed cut path and the closed outline."""
    return min(
        min(_seg_dist(p, poly[i], poly[(i + 1) % len(poly)]) for p in path for i in range(len(poly))),
        min(_seg_dist(q, path[j], path[(j + 1) % len(path)]) for q in poly for j in range(len(path))),
    )


def _passes(gcode):
    """XY cut points of each pass (G1 moves carrying X/Y), in order."""
    passes, cur = [], None
    for ln in gcode.splitlines():
        if ln.startswith("( Pass "):
            cur = []
            passes.append(cur)
        elif cur is not None and ln.startswith("G1") and " X" in ln:
            cur.append((float(re.search(r"X(-?\d+\.\d+)", ln).group(1)),
                        float(re.search(r"Y(-?\d+\.\d+)", ln).group(1))))
    return passes


def _cyclic_equal(a, b, tol=1e-9):
    """Same closed polygon (same vertex cycle and direction), start point normalised."""
    if len(a) != len(b):
        return False
    for k in range(len(b)):
        if all(math.dist(a[i], b[(i + k) % len(b)]) <= tol for i in range(len(a))):
            return True
    return False


def _outline(style):
    return AcousticBodyGenerator.from_style(style).generate_outline().points


def _generator_with_points(style, points, monkeypatch):
    gen = AcousticBodyGenerator.from_style(style)
    real = gen.generate_outline()
    monkeypatch.setattr(type(gen), "generate_outline", lambda self: dataclasses.replace(real, points=list(points)))
    return gen


def _pre_r6_offset(points, offset):
    """The pre-R6 `_offset_path`: averaged left normal, "positive = outward" whatever the winding."""
    out = []
    n = len(points)
    for i in range(n):
        p0, p1, p2 = points[(i - 1) % n], points[i], points[(i + 1) % n]
        dx1, dy1 = p1[0] - p0[0], p1[1] - p0[1]
        len1 = math.sqrt(dx1**2 + dy1**2) or 1
        n1 = (-dy1 / len1, dx1 / len1)
        dx2, dy2 = p2[0] - p1[0], p2[1] - p1[1]
        len2 = math.sqrt(dx2**2 + dy2**2) or 1
        n2 = (-dy2 / len2, dx2 / len2)
        nx, ny = (n1[0] + n2[0]) / 2, (n1[1] + n2[1]) / 2
        nlen = math.sqrt(nx**2 + ny**2) or 1
        out.append((p1[0] + nx / nlen * offset, p1[1] + ny / nlen * offset))
    return out


# ─── Property: winding never changes the toolpath ─────────────────────────────

@pytest.mark.parametrize("style", STYLES)
@pytest.mark.parametrize("side,radius", [(OffsetSide.OUTSIDE, TOOL_D / 2), (OffsetSide.INSIDE, BINDING_TOOL_D / 2)])
def test_cw_and_ccw_copies_give_identical_offset(style, side, radius):
    pts = _outline(style)
    reversed_pts = list(reversed(pts))
    assert _signed_area(pts) * _signed_area(reversed_pts) < 0
    assert _cyclic_equal(offset_closed_profile(pts, radius, side), offset_closed_profile(reversed_pts, radius, side))


@pytest.mark.parametrize("style", STYLES)
def test_cw_and_ccw_copies_give_identical_gcode_toolpaths(style, monkeypatch):
    pts = _outline(style)
    gens = [_generator_with_points(style, p, monkeypatch) for p in (pts, list(reversed(pts)))]
    # pass 1 carries no tabs: its cut moves are path[1:] then the closing move to path[0]
    perim = [_passes(g.generate_perimeter_gcode())[0] for g in gens]
    binding = [_passes(g.generate_binding_channel_gcode())[0] for g in gens]
    for a, b in (perim, binding):
        assert len(a) == len(pts)
        assert _cyclic_equal(a, b, tol=0.0)


# ─── Containment: OUTSIDE contains, INSIDE is contained ───────────────────────

@pytest.mark.parametrize("style", STYLES)
def test_outside_offset_contains_profile(style):
    pts = _outline(style)
    for copy in (pts, list(reversed(pts))):
        path = offset_closed_profile(copy, TOOL_D / 2, OffsetSide.OUTSIDE)
        assert all(_inside(p, path) for p in pts)
        assert not any(_inside(p, pts) for p in path)
        assert _clearance(path, pts) > 0


@pytest.mark.parametrize("style", STYLES)
def test_inside_offset_is_contained_by_profile(style):
    pts = _outline(style)
    for copy in (pts, list(reversed(pts))):
        path = offset_closed_profile(copy, BINDING_TOOL_D / 2, OffsetSide.INSIDE)
        assert all(_inside(p, pts) for p in path)
        assert _clearance(path, pts) > 0


def test_wrong_side_offset_fails_verification():
    """The pre-R6 offset of a counter-clockwise outline, submitted as OUTSIDE, must raise."""
    pts = _outline("dreadnought")
    assert _signed_area(pts) > 0  # served counter-clockwise
    legacy = _pre_r6_offset(pts, TOOL_D / 2)
    with pytest.raises(OffsetContainmentError):
        verify_offset_containment(pts, legacy, OffsetSide.OUTSIDE)
    inside = offset_closed_profile(pts, TOOL_D / 2, OffsetSide.INSIDE)
    with pytest.raises(OffsetContainmentError):
        verify_offset_containment(pts, inside, OffsetSide.OUTSIDE)
    outside = offset_closed_profile(pts, TOOL_D / 2, OffsetSide.OUTSIDE)
    with pytest.raises(OffsetContainmentError):
        verify_offset_containment(pts, outside, OffsetSide.INSIDE)


def test_offset_crossing_the_profile_fails_verification():
    square = [(0.0, 0.0), (0.0, 100.0), (100.0, 100.0), (100.0, 0.0)]
    straddling = [(-3.0, -3.0), (-3.0, 103.0), (50.0, 50.0), (103.0, -3.0)]
    with pytest.raises(OffsetContainmentError):
        verify_offset_containment(square, straddling, OffsetSide.OUTSIDE)


def test_inside_offset_larger_than_the_part_raises():
    """An INSIDE offset that cannot fit inside the part is an error, not a silent pass."""
    strip = [(0.0, 0.0), (10.0, 0.0), (10.0, 2.0), (0.0, 2.0)]
    with pytest.raises(OffsetContainmentError):
        offset_closed_profile(strip, 1.5, OffsetSide.INSIDE)
    gen = AcousticBodyGenerator.from_style("dreadnought")
    with pytest.raises(OffsetContainmentError):
        gen.generate_binding_channel_gcode(tool_diameter_mm=600.0)


@pytest.mark.parametrize("bad", ["sideways", "INSIDE", None])
def test_unknown_side_is_rejected(bad):
    gen = AcousticBodyGenerator.from_style("dreadnought")
    with pytest.raises(ValueError):
        gen.generate_perimeter_gcode(offset_direction=bad)


@pytest.mark.parametrize("distance", [0.0, -3.175, float("nan"), float("inf")])
def test_non_positive_or_non_finite_distance_is_rejected(distance):
    with pytest.raises(ValueError):
        offset_closed_profile(_outline("dreadnought"), distance, OffsetSide.OUTSIDE)


def test_inside_request_on_perimeter_is_contained():
    pts = _outline("dreadnought")
    first = _passes(AcousticBodyGenerator.from_style("dreadnought").generate_perimeter_gcode(offset_direction="inside"))[0]
    assert all(_inside(p, pts) for p in first)


# ─── Emitted G-code ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("style", STYLES)
def test_binding_channel_lies_inside_the_part(style):
    pts = _outline(style)
    gcode = AcousticBodyGenerator.from_style(style).generate_binding_channel_gcode()
    for cut in _passes(gcode):
        assert all(_inside(p, pts) for p in cut)


@pytest.mark.parametrize("style", STYLES)
def test_perimeter_profile_cuts_outside_the_outline(style):
    pts = _outline(style)
    gcode = AcousticBodyGenerator.from_style(style).generate_perimeter_gcode()
    for cut in _passes(gcode):
        assert not any(_inside(p, pts) for p in cut)
    # the (tab-free) first pass encloses the outline
    assert all(_inside(p, _passes(gcode)[0]) for p in pts)


def test_dreadnought_profile_now_encloses_the_outline():
    """CLAIM 037-23: before R6 the cut was 398.56 x 504.80 against a 403.98 x 510.22 outline."""
    pts = _outline("dreadnought")
    ow = max(p[0] for p in pts) - min(p[0] for p in pts)
    oh = max(p[1] for p in pts) - min(p[1] for p in pts)
    cut = [p for c in _passes(AcousticBodyGenerator.from_style("dreadnought").generate_perimeter_gcode()) for p in c]
    assert max(p[0] for p in cut) - min(p[0] for p in cut) > ow
    assert max(p[1] for p in cut) - min(p[1] for p in cut) > oh


@pytest.mark.xfail(strict=True, reason=CORNER_JOIN_PENDING)
def test_dreadnought_outside_profile_extents_acceptance():
    """Order acceptance: extents >= outline + tool diameter (403.98 x 510.22 outline, 6.35 mm tool)."""
    pts = _outline("dreadnought")
    ow = max(p[0] for p in pts) - min(p[0] for p in pts)
    oh = max(p[1] for p in pts) - min(p[1] for p in pts)
    cut = [p for c in _passes(AcousticBodyGenerator.from_style("dreadnought").generate_perimeter_gcode()) for p in c]
    assert max(p[0] for p in cut) - min(p[0] for p in cut) >= ow + TOOL_D - GCODE_TOL
    assert max(p[1] for p in cut) - min(p[1] for p in cut) >= oh + TOOL_D - GCODE_TOL


@pytest.mark.xfail(strict=True, reason=CORNER_JOIN_PENDING)
@pytest.mark.parametrize("style", STYLES)
def test_outside_profile_encloses_outline_by_tool_radius(style):
    pts = _outline(style)
    path = offset_closed_profile(pts, TOOL_D / 2, OffsetSide.OUTSIDE)
    assert _clearance(path, pts) >= TOOL_D / 2 - 1e-6


# ─── Right-side output stays identical ────────────────────────────────────────

@pytest.mark.parametrize("style", STYLES)
def test_canonical_winding_input_keeps_pre_r6_path(style):
    """Input already in the canonical (clockwise) winding: the path is the pre-R6 construction."""
    pts = _outline(style)
    cw = pts if _signed_area(pts) < 0 else [pts[0]] + pts[:0:-1]
    assert offset_closed_profile(cw, TOOL_D / 2, OffsetSide.OUTSIDE) == _pre_r6_offset(cw, TOOL_D / 2)
    assert offset_closed_profile(cw, BINDING_TOOL_D / 2, OffsetSide.INSIDE) == _pre_r6_offset(cw, -BINDING_TOOL_D / 2)


def test_j45_right_side_gcode_is_unchanged():
    """j45 is the one style served clockwise; its pre-R6 perimeter and binding were on the right side."""
    pts = _outline("j45")
    assert _signed_area(pts) < 0
    gen = AcousticBodyGenerator.from_style("j45")
    perim = _passes(gen.generate_perimeter_gcode())[0]
    binding = _passes(gen.generate_binding_channel_gcode())[0]
    for cut, offset in ((perim, TOOL_D / 2), (binding, -BINDING_TOOL_D / 2)):
        ref = _pre_r6_offset(pts, offset)
        expected = [(round(x, 3), round(y, 3)) for x, y in ref[1:] + ref[:1]]
        assert cut == expected
