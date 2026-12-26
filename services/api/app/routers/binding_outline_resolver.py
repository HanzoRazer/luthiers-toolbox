"""Resolve binding body-style outlines.

J-45 aliases use the closed Brunel v5 sample. Other styles keep the JSON
outlines. A J-45 resolve failure is a structured 422 with no legacy fallback.
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Tuple

from fastapi import HTTPException

from app.instrument_geometry.body.j45_binding_outline import closed_j45_v5_binding_outline
from app.instrument_geometry.body.detailed_outlines import load_active_outline_rows
from app.instrument_geometry.datum import DatumContractError

Pt2D = Tuple[float, float]

BODY_OUTLINES_PATH = Path(__file__).parent.parent / "instrument_geometry" / "body" / "body_outlines.json"

BODY_STYLE_ALIASES: Dict[str, str] = {
    "om": "om_000",
    "om-000": "om_000",
    "om000": "om_000",
    "000": "om_000",
    "triple-o": "om_000",
    "strat": "stratocaster",
    "stratocaster": "stratocaster",
    "lp": "les_paul",
    "lespaul": "les_paul",
    "les-paul": "les_paul",
    "les_paul": "les_paul",
    "j45": "j45",
    "j-45": "j45",
    "dreadnought": "dreadnought",
    "dread": "dreadnought",
    "classical": "classical",
    "jumbo": "jumbo",
    "sg": "gibson_sg",
    "gibson-sg": "gibson_sg",
}


def load_body_outlines() -> Dict[str, List[List[float]]]:
    """Load ordinary binding outlines, never the archived J-45 row."""
    if not BODY_OUTLINES_PATH.exists():
        raise RuntimeError(f"Body outlines file not found: {BODY_OUTLINES_PATH}")

    return load_active_outline_rows(BODY_OUTLINES_PATH)


def closed_j45_v5_binding_outline_or_refuse() -> List[Pt2D]:
    """Return the closed v5 ring, or raise a structured HTTP refusal."""
    try:
        return closed_j45_v5_binding_outline()
    except DatumContractError as exc:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "DATUM_CONTRACT_REFUSED",
                "datum_code": exc.code,
                "reason": str(exc),
            },
        ) from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "J45_CANONICAL_GEOMETRY_UNAVAILABLE",
                "reason": str(exc),
            },
        ) from exc


def resolve_body_outline(body_style: str) -> Tuple[str, List[Pt2D]]:
    """Resolve body_style to canonical outline polyline."""
    style_key = body_style.lower().strip().replace(" ", "_")
    canonical_key = BODY_STYLE_ALIASES.get(style_key, style_key)

    if canonical_key == "j45":
        return canonical_key, closed_j45_v5_binding_outline_or_refuse()

    outlines = load_body_outlines()

    if canonical_key not in outlines:
        available = list(outlines.keys())
        raise HTTPException(
            status_code=404,
            detail={
                "error": f"Body style '{body_style}' not found",
                "resolved_key": canonical_key,
                "available_styles": available[:10],
                "total_available": len(available),
            },
        )

    raw_points = outlines[canonical_key]
    points: List[Pt2D] = [(float(p[0]), float(p[1])) for p in raw_points]
    return canonical_key, points
