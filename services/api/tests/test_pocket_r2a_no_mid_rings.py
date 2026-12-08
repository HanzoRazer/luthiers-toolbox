"""POCKET-R2a: no point-averaged mid-rings.

``adaptive_local_stepover`` used to insert a "mid-ring" whose point i was the
average of point i of two consecutive rings. Consecutive rings differ in start
point and vertex count, and on an island pocket one is often the outer contour
and the next the island contour, so the average is not an offset of anything:
on the island and U pockets those rings swept 385.53 and 378.54 mm2 outside the
pocket (union of swept area, 6 mm tool, stepover 0.45, R1 main e3764da0).

Every ring the planner cuts must now be a true offset ring from
``build_offset_stacks_robust``.
"""
from __future__ import annotations

import pytest
from shapely.geometry import LineString
from shapely.ops import unary_union

from _pocket_cut_metrics import ISLAND_40_20_60_40, RECT_100x60, U_SHAPE, allowed_region
from app.cam.adaptive_core_l1 import build_offset_stacks_robust
from app.cam.adaptive_core_l2 import adaptive_local_stepover

TOOL = 6.0
POCKETS = [
    pytest.param(RECT_100x60, [], id="rectangle"),
    pytest.param(RECT_100x60, [ISLAND_40_20_60_40], id="island"),
    pytest.param(U_SHAPE, [], id="u_shape"),
]


def _rings(boundary, islands):
    return build_offset_stacks_robust(boundary, islands, TOOL, 0.45, 0.5, arc_tolerance_mm=0.8)


def _outside(rings, allowed):
    swept = unary_union([LineString(list(r) + [r[0]]).buffer(TOOL / 2, quad_segs=32) for r in rings])
    return swept.difference(allowed).area


@pytest.mark.parametrize("boundary, islands", POCKETS)
def test_only_true_offset_rings_are_returned(boundary, islands):
    rings = _rings(boundary, islands)
    out = adaptive_local_stepover(rings, 0.45, TOOL)
    assert out == rings


@pytest.mark.parametrize("boundary, islands", POCKETS)
def test_stepover_stage_adds_no_cut_outside(boundary, islands):
    """Whatever the offset rings cut outside (R2c), this stage adds nothing."""
    rings = _rings(boundary, islands)
    allowed = allowed_region(boundary, islands)
    assert _outside(adaptive_local_stepover(rings, 0.45, TOOL), allowed) == pytest.approx(
        _outside(rings, allowed), abs=1e-6
    )


@pytest.mark.parametrize("bad", [0.01, 2.0])
def test_target_stepover_still_validated(bad):
    with pytest.raises(ValueError):
        adaptive_local_stepover(_rings(RECT_100x60, []), bad, TOOL)
