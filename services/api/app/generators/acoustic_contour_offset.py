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
