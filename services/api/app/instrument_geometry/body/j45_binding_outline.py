"""Closed Brunel v5 polyline for new J-45 binding readers.

Samples the canonical finished perimeter at the established preview chord
error and closes the ring once. Callers refuse on failure; this module does
not fall back to the legacy 30-point inset.
"""

from __future__ import annotations

from app.instrument_geometry.body.j45_datum import sample_perimeter
from app.instrument_geometry.body.j45_output import PREVIEW_CHORD_ERROR_MM
from app.instrument_geometry.datum import DatumContractError

Pt2D = tuple[float, float]


def closed_j45_v5_binding_outline() -> list[Pt2D]:
    """Return the sampled Brunel v5 ring, closed exactly once."""
    from app.instrument_geometry.body.j45_v5 import resolve_brunel_v5

    resolved = resolve_brunel_v5()
    sampled = sample_perimeter(resolved.perimeter, PREVIEW_CHORD_ERROR_MM)
    points: list[Pt2D] = [(float(x), float(y)) for x, y in sampled]
    if len(points) < 3:
        raise DatumContractError("open_profile", "J-45 v5 sample has too few points")
    if points[0] != points[-1]:
        points.append(points[0])
    return points
