"""Required cut direction for an acoustic cutter path.

The spindle line these programs write is M3, which is clockwise. Climb milling
then travels clockwise on an outside cut and counter-clockwise on an inside
cut. Conventional milling is the reverse. ``manual`` and ``mixed`` are names
in ``CutDirection`` and are not defined for these operations.

The offset library returns one counter-clockwise contour. This module turns
that contour so the travel matches the operation. It does not choose a
direction when the caller omits one.
"""

from __future__ import annotations

from typing import Sequence

from app.instrument_geometry.datum import DatumContractError
from app.util.gcode.comment import gcode_comment

Point = tuple[float, float]
DEFINED_CUT_DIRECTIONS = frozenset({"climb", "conventional"})


def require_defined_cut_direction(cut_direction: str | None) -> str:
    """Climb or conventional. Anything else is refused, including an omission."""
    if cut_direction in ("manual", "mixed"):
        raise DatumContractError("cut_direction", "manual and mixed are not defined")
    if cut_direction not in DEFINED_CUT_DIRECTIONS:
        raise DatumContractError("cut_direction", "cut direction is required")
    return cut_direction


def travel_is_ccw(cut_direction: str, *, inside: bool) -> bool:
    """True when M3 (clockwise spindle) makes this operation travel CCW."""
    climb = cut_direction == "climb"
    if inside:
        return climb
    return not climb


def signed_area(points: Sequence[Point]) -> float:
    """Positive when the ring travels counter-clockwise."""
    count = len(points)
    return sum(
        points[index][0] * points[(index + 1) % count][1]
        - points[(index + 1) % count][0] * points[index][1]
        for index in range(count)
    ) / 2.0


def orient_cut_travel(
    points: Sequence[Point],
    cut_direction: str | None,
    *,
    inside: bool,
    keep_start: bool = False,
) -> list[Point]:
    """Return the cutter path wound for this operation.

    ``keep_start`` holds the first point, for a declared v5 ring whose plunge
    is the neck-end tool centre. Other outlines reverse the whole list, which
    is the library start.
    """
    direction = require_defined_cut_direction(cut_direction)
    contour = [(float(x), float(y)) for x, y in points]
    is_ccw = signed_area(contour) > 0
    if is_ccw != travel_is_ccw(direction, inside=inside):
        if keep_start and contour:
            contour = [contour[0], *reversed(contour[1:])]
        else:
            contour.reverse()
    return contour


def cut_direction_header(cut_direction: str, *, inside: bool) -> str:
    """One header line. The spindle these programs write is M3."""
    side = "inside" if inside else "outside"
    travel = "CCW" if travel_is_ccw(cut_direction, inside=inside) else "CW"
    return gcode_comment(f" Cut direction: {cut_direction}, {side}, travel {travel}, spindle M3 CW ")
