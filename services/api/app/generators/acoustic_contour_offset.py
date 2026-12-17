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
    return [(float(x), float(y)) for x, y in offset[0]]


def require_v5_neck_start(path: Sequence[Point], distance_mm: float) -> list[Point]:
    """Start a declared v5-frame ring at the neck-end tool centre.

    Outside distance is positive, so the centre is ``(0, -tool_radius)``.
    Inside distance is negative, so it is ``(0, +tool_radius)``. A ring that
    does not pass within the arc tolerance of that point is refused. Outlines
    with no declared v5 frame do not call this.
    """
    target = (0.0, -float(distance_mm))
    started = _rotate_onto(list(path), target)
    if started is None:
        raise DatumContractError(
            "neck_start",
            f"v5 ring does not pass through ({target[0]:.3f}, {target[1]:.3f})",
        )
    return started


def _rotate_onto(path: list[Point], target: Point) -> list[Point] | None:
    """Rotate a closed ring onto ``target``, or None when it is not on the ring."""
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
        return None
    _error, index, ratio = best
    if ratio <= 1e-6:
        return path[index:] + path[:index]
    nxt = (index + 1) % count
    if ratio >= 1.0 - 1e-6:
        return path[nxt:] + path[:nxt]
    return [target, *path[nxt:], *path[:nxt]]
