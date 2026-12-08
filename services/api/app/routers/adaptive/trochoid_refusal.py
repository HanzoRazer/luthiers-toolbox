"""Refusal of trochoidal milling for adaptive pocket plans (POCKET-R5)."""
from __future__ import annotations

from fastapi import HTTPException

from ...schemas.adaptive_schemas import PlanIn


#: POCKET-R5 refusal reason for use_trochoids=true.
TROCHOIDS_NOT_SUPPORTED = "TROCHOIDS_NOT_SUPPORTED"


def refuse_trochoids(body: PlanIn) -> None:
    """Refuse trochoidal milling: the generator emits arcs that are not arcs (POCKET-R5).

    ``trochoid_l3.insert_trochoids`` ends every G3 at a different radius from the
    one it starts on (4.04 vs 1.68 mm for radius 1.5, pitch 3), runs its G2
    arcs at 3.4-4.0 mm instead of the requested radius, and loops past the end
    of the segment. GRBL rejects such a G3 (arc radius error); other
    controllers cut something undefined. Until a correct generator exists, a
    request for trochoids is refused rather than ignored.
    """
    if body.use_trochoids:
        raise HTTPException(
            status_code=422,
            detail={
                "reason": TROCHOIDS_NOT_SUPPORTED,
                "message": (
                    "Trochoidal milling is not available: the trochoid generator emits "
                    "G3 arcs whose start and end radii differ. Plan without "
                    "use_trochoids."
                ),
            },
        )
