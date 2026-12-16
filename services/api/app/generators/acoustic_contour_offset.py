"""One closed cutter-center contour from a finished acoustic edge.

``distance_mm`` is cutter compensation only. Positive places the cutter center
outside the finished edge; negative places it inside. Design clearance is not
added to this distance. The sign is outward or inward regardless of whether
the input winds clockwise or counter-clockwise.

Cutter-center arcs are flattened to ``OFFSET_ARC_TOLERANCE_MM``. Callers that
need the finished edge back compare that recovered boundary with the intended
contour; that tolerance is not a substitute for the comparison.

``HAS_PYCLIPPER`` is imported from ``app.cam.polygon_offset_n17`` on each call.
When it is false this refuses. The library's miter fallback is
winding-dependent, and this module does not call it.
"""

from __future__ import annotations

import math
from typing import Sequence

from app.cam.polygon_offset_n17 import offset_polygon_mm
from app.instrument_geometry.datum import DatumContractError

# Maximum chord error of a flattened cutter-center arc.
OFFSET_ARC_TOLERANCE_MM = 0.05

Point = tuple[float, float]


def offset_closed_contour(points: Sequence[Point], distance_mm: float) -> list[Point]:
    """Return the single closed cutter-center contour, or refuse."""
    from app.cam.polygon_offset_n17 import HAS_PYCLIPPER

    if not HAS_PYCLIPPER:
        raise DatumContractError(
            "open_profile",
            "offset needs pyclipper; the fallback is winding-dependent",
        )

    contour = [(float(x), float(y)) for x, y in points]
    if len(contour) >= 2 and contour[0] == contour[-1]:
        contour = contour[:-1]
    if len(contour) < 3:
        raise DatumContractError("open_profile", "offset needs one closed contour")

    offset = offset_polygon_mm(
        contour,
        distance_mm,
        join_type="round",
        arc_tolerance=OFFSET_ARC_TOLERANCE_MM,
    )
    if not offset or len(offset) != 1 or len(offset[0]) < 3:
        raise DatumContractError("open_profile", "offset did not return one closed contour")
    ring = [(float(x), float(y)) for x, y in offset[0]]
    # The library's first vertex is not the neck. Start at the tool centre on
    # the neck-end centerline when that point lies on this ring.
    return _start_at(ring, (0.0, -float(distance_mm)))


def to_v5_frame(points: Sequence[Point]) -> list[Point]:
    """Neck-end centerline at the origin and the body in +Y.

    An outline that already passes through the origin is left alone. Any other
    outline is translated so its minimum-Y point, the neck end these outlines
    use, sits on the origin.
    """
    contour = [(float(x), float(y)) for x, y in points]
    if any(math.hypot(x, y) <= OFFSET_ARC_TOLERANCE_MM for x, y in contour):
        return contour
    neck = min(contour, key=lambda point: (point[1], abs(point[0])))
    return [(point[0] - neck[0], point[1] - neck[1]) for point in contour]


def cutter_centre_path(points: Sequence[Point], distance_mm: float) -> list[Point]:
    """Offset a body that has been placed in the v5 frame.

    The ring starts at the neck-end tool centre, ``(0, -distance)``. Outside
    distance is positive, so that point is ``(0, -tool_radius)``.
    """
    return offset_closed_contour(to_v5_frame(points), distance_mm)


def _start_at(path: list[Point], target: Point) -> list[Point]:
    """Rotate a closed ring so travel begins at ``target`` when it lies on the ring."""
    count = len(path)
    best: tuple[float, int, float] | None = None
    for index in range(count):
        x0, y0 = path[index]
        x1, y1 = path[(index + 1) % count]
        dx, dy = x1 - x0, y1 - y0
        length_sq = dx * dx + dy * dy
        if length_sq <= 0.0:
            continue
        ratio = ((target[0] - x0) * dx + (target[1] - y0) * dy) / length_sq
        ratio = min(1.0, max(0.0, ratio))
        error = math.hypot(x0 + ratio * dx - target[0], y0 + ratio * dy - target[1])
        if best is None or error < best[0]:
            best = (error, index, ratio)
    if best is None or best[0] > OFFSET_ARC_TOLERANCE_MM:
        return path
    _error, index, ratio = best
    if ratio <= 1e-6:
        return path[index:] + path[:index]
    nxt = (index + 1) % count
    if ratio >= 1.0 - 1e-6:
        return path[nxt:] + path[:nxt]
    # The round join can miss the centre by less than the arc tolerance.
    # The plunge is the centre.
    return [target, *path[nxt:], *path[:nxt]]
