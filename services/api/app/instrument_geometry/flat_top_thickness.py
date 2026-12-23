"""One shared flat-top plate thickness. J-45 and D-28 1937 reference it."""

from __future__ import annotations

import json
from pathlib import Path

from .dimension_variant import starting_value

SHARED_ID = "flat_top_plate_thickness"
_PATH = Path(__file__).resolve().parent / "specs" / "flat_top_plate_thickness.json"
REFERENCING_MODELS = frozenset({"j_45", "martin_d28_1937"})


def load_shared_plate_thickness() -> dict:
    """The shared entry. Callers read variants from this object, not a copy."""
    record = json.loads(_PATH.read_text(encoding="utf-8"))
    if record.get("id") != SHARED_ID:
        raise ValueError("shared plate thickness id mismatch")
    return record


def resolve_flat_top_thickness(model_id: str) -> dict[str, float]:
    """Starting top, back, and side thickness for a model that references the entry."""
    if model_id not in REFERENCING_MODELS:
        raise ValueError(f"{model_id} does not reference {SHARED_ID}")
    shared = load_shared_plate_thickness()
    return {
        "top_mm": starting_value(shared["top_mm"], "top_mm"),
        "back_mm": starting_value(shared["back_mm"], "back_mm"),
        "sides_before_bending_mm": starting_value(
            shared["sides_before_bending_mm"], "sides_before_bending_mm"
        ),
        "ref": SHARED_ID,
    }
