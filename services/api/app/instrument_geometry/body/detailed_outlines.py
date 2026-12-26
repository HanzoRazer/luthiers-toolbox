"""
Guitar Body Outlines for ToolBox

Active coordinate data loaded from body_outlines.json, excluding the J-45 inset.
The retained J-45 row is historical DXF extraction evidence.
Source DXFs archived 2026-02-07 (code owner decision: Python data is truth source).

Usage:
    from app.instrument_geometry.body.detailed_outlines import BODY_OUTLINES
    outline = BODY_OUTLINES["stratocaster"]
"""

from __future__ import annotations

import json
from pathlib import Path

_JSON_PATH = Path(__file__).parent / "body_outlines.json"


def load_active_outline_rows(path: Path = _JSON_PATH) -> dict:
    """Return only catalog outlines eligible for ordinary lookup."""
    with path.open(encoding="utf-8") as file:
        rows = json.load(file)
    rows.pop("j45", None)
    return rows


def load_historical_j45_outline() -> list[tuple[float, float]]:
    """Read the archived J-45 XY inset explicitly for diagnostics."""
    with _JSON_PATH.open(encoding="utf-8") as file:
        return [tuple(point) for point in json.load(file)["j45"]]


# Load once on import; convert JSON arrays back to tuples for
# compatibility with downstream geometry code.
BODY_OUTLINES = {
    key: [tuple(pt) for pt in pts]
    for key, pts in load_active_outline_rows().items()
}
