"""J-45 side lengths computed from the v5 outline. They are not stored.

Outside length is the half-perimeter from the neck-end centre to the tail
centre, from resolve_brunel_v5. Inside and mid lengths follow the side
thickness. Row 136 stays PROPOSED: the outside length is not checked against
a Gibson source.
"""

from __future__ import annotations

import math

from .j45_datum import arc_geometry
from .j45_v5 import resolve_brunel_v5


def _segment_length_mm(segment) -> float:
    if abs(segment.bulge) <= 1e-15:
        dx = segment.end[0] - segment.start[0]
        dy = segment.end[1] - segment.start[1]
        return math.hypot(dx, dy)
    _center, radius, _start, sweep = arc_geometry(segment.start, segment.end, segment.bulge)
    return abs(radius * sweep)


def j45_outside_side_length_mm() -> float:
    """Mean of the two half-perimeters. The halves agree within 0.01 mm."""
    segments = resolve_brunel_v5().perimeter.segments
    if len(segments) < 2 or len(segments) % 2:
        raise ValueError("v5 perimeter does not split into two sides")
    mid = len(segments) // 2
    left = sum(_segment_length_mm(segment) for segment in segments[:mid])
    right = sum(_segment_length_mm(segment) for segment in segments[mid:])
    if abs(left - right) > 0.01:
        raise ValueError("v5 side lengths differ by more than 0.01 mm")
    return (left + right) / 2.0


def _require_thickness(side_thickness_mm: object) -> float:
    if isinstance(side_thickness_mm, bool) or not isinstance(side_thickness_mm, (int, float)):
        raise ValueError("side thickness must be a finite number greater than 0")
    thickness = float(side_thickness_mm)
    if not math.isfinite(thickness) or thickness <= 0.0:
        raise ValueError("side thickness must be a finite number greater than 0")
    return thickness


def j45_side_lengths(side_thickness_mm: float) -> dict[str, float]:
    """Outside, inside, and mid side length for one side, in millimetres.

    inside = outside - pi * t
    mid = outside - pi * t / 2
    """
    thickness = _require_thickness(side_thickness_mm)
    outside = j45_outside_side_length_mm()
    return {
        "outside_mm": outside,
        "inside_mm": outside - math.pi * thickness,
        "mid_mm": outside - math.pi * thickness / 2.0,
        "side_thickness_mm": thickness,
    }
