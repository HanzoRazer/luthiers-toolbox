"""J1: the acoustic perimeter offset follows winding and is cutter compensation only.

Positive distance is the cutter radius outside the finished edge. Design
clearance is not part of that distance. The implied cut boundary is the cutter
center moved back onto the part by the same radius; for the J-45 that boundary
is compared with the intended contour. Cutter-center arcs are flattened to
OFFSET_ARC_TOLERANCE_MM, stated separately from the contour comparison.
"""

from __future__ import annotations

import math

import pytest

from app.cam import polygon_offset_n17
from app.generators.acoustic_body_generator import AcousticBodyGenerator
from app.generators.acoustic_contour_offset import offset_closed_contour
from app.instrument_geometry.body.j45_output import scoped_outline_payload
from app.instrument_geometry.body.j45_v5 import resolve_brunel_v5
from app.instrument_geometry.datum import DatumContractError

# Cutter-center arcs are flattened to this chord error.
OFFSET_ARC_TOLERANCE_MM = 0.05
CUTTER_RADIUS_MM = 5.0
SQUARE = ((0.0, 0.0), (100.0, 0.0), (100.0, 100.0), (0.0, 100.0))


def _generator() -> AcousticBodyGenerator:
    return AcousticBodyGenerator.from_style("dreadnought")


def _bounds(points):
    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    return (min(xs), min(ys), max(xs), max(ys))


def _segment_distance(point, start, end) -> float:
    vx, vy = end[0] - start[0], end[1] - start[1]
    length_sq = vx * vx + vy * vy
    if length_sq <= 1e-18:
        return math.hypot(point[0] - start[0], point[1] - start[1])
    ratio = ((point[0] - start[0]) * vx + (point[1] - start[1]) * vy) / length_sq
    ratio = max(0.0, min(1.0, ratio))
    return math.hypot(point[0] - (start[0] + ratio * vx), point[1] - (start[1] + ratio * vy))


def _max_distance(samples, contour) -> float:
    count = len(contour)
    return max(
        min(
            _segment_distance(point, contour[index], contour[(index + 1) % count])
            for index in range(count)
        )
        for point in samples
    )


def _equivalent(left, right) -> None:
    assert _max_distance(left, right) <= OFFSET_ARC_TOLERANCE_MM
    assert _max_distance(right, left) <= OFFSET_ARC_TOLERANCE_MM


def test_ccw_control_square_offsets_outward_by_the_cutter_radius():
    """Pinned-base regression: a CCW square used to shrink instead of grow."""
    path = _generator()._offset_path(list(SQUARE), CUTTER_RADIUS_MM)
    assert _bounds(path) == pytest.approx((-5.0, -5.0, 105.0, 105.0), abs=1e-6)


def test_cw_and_ccw_control_square_offsets_match():
    generator = _generator()
    ccw = generator._offset_path(list(SQUARE), CUTTER_RADIUS_MM)
    cw = generator._offset_path(list(reversed(SQUARE)), CUTTER_RADIUS_MM)
    _equivalent(ccw, cw)
    inside = generator._offset_path(list(reversed(SQUARE)), -CUTTER_RADIUS_MM)
    assert _bounds(inside) == pytest.approx((5.0, 5.0, 95.0, 95.0), abs=1e-6)


def test_brunel_v5_windings_share_an_implied_cut_boundary():
    intended = list(scoped_outline_payload(resolve_brunel_v5(), "j45", 1.0).points)
    generator = _generator()
    radius = 3.175
    ccw_center = generator._offset_path(intended, radius)
    cw_center = generator._offset_path(list(reversed(intended)), radius)
    _equivalent(ccw_center, cw_center)

    outline_bounds = _bounds(intended)
    center_bounds = _bounds(ccw_center)
    assert center_bounds[0] < outline_bounds[0] - (radius - OFFSET_ARC_TOLERANCE_MM)
    assert center_bounds[2] > outline_bounds[2] + (radius - OFFSET_ARC_TOLERANCE_MM)

    implied = generator._offset_path(ccw_center, -radius)
    assert _max_distance(implied, intended) <= OFFSET_ARC_TOLERANCE_MM
    assert _max_distance(intended, implied) <= OFFSET_ARC_TOLERANCE_MM


def test_dreadnought_windings_offset_the_same_way():
    intended = _generator().generate_outline().points
    generator = _generator()
    radius = 3.175
    ccw_center = generator._offset_path(intended, radius)
    cw_center = generator._offset_path(list(reversed(intended)), radius)
    _equivalent(ccw_center, cw_center)
    outline_bounds = _bounds(intended)
    center_bounds = _bounds(ccw_center)
    assert center_bounds[0] < outline_bounds[0]
    assert center_bounds[2] > outline_bounds[2]


def test_missing_pyclipper_is_refused(monkeypatch):
    """The winding-dependent fallback is not a cutter-center contour.

    Before this refusal, the same monkeypatch on the CCW 100 mm square
    offset by +5 mm returned bounds (5, 5, 95, 95).
    """
    monkeypatch.setattr(polygon_offset_n17, "HAS_PYCLIPPER", False)
    with pytest.raises(
        DatumContractError,
        match="offset needs pyclipper; the fallback is winding-dependent",
    ):
        offset_closed_contour(SQUARE, CUTTER_RADIUS_MM)


def test_empty_or_split_offset_is_refused():
    generator = _generator()
    with pytest.raises(DatumContractError, match="one closed contour"):
        generator._offset_path([], CUTTER_RADIUS_MM)
    with pytest.raises(DatumContractError, match="one closed contour"):
        generator._offset_path([(0.0, 0.0), (1.0, 0.0)], CUTTER_RADIUS_MM)

    # Two blocks joined by a 2 mm neck. An inward offset past half that neck splits.
    waist = [
        (0, 0), (20, 0), (20, 9), (30, 9), (30, 0), (50, 0),
        (50, 20), (30, 20), (30, 11), (20, 11), (20, 20), (0, 20),
    ]
    with pytest.raises(DatumContractError, match="one closed contour"):
        generator._offset_path(waist, -1.2)
