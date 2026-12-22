"""Variant records for reconciled flat-top dimensions.

A touched quantity is a list of variants. A reader that needs one value takes
the starting variant explicitly. It does not fall back to a bare number, and
it does not pick a non-starting variant.
"""

from __future__ import annotations

import math
from typing import Any

PROVENANCE = frozenset(
    {"SOURCED", "SOURCED_CLAIMED", "MEASURED", "DERIVED", "PLACEHOLDER", "UNKNOWN"}
)
UNITS = frozenset({"mm", "in", "deg"})
REQUIRED = ("value", "unit", "provenance", "source", "starting")


class DimensionVariantError(ValueError):
    """A quantity is not a variant list, or it has no single starting variant."""


def variant(
    value: float,
    unit: str,
    provenance: str,
    source: str,
    starting: bool,
) -> dict[str, Any]:
    """Build one variant. The caller still has to place it in a checked list."""
    record = {
        "value": value,
        "unit": unit,
        "provenance": provenance,
        "source": source,
        "starting": starting,
    }
    _check_variant(record)
    return record


def _check_variant(record: object) -> None:
    if not isinstance(record, dict):
        raise DimensionVariantError("a variant must be an object")
    missing = [key for key in REQUIRED if key not in record]
    if missing:
        raise DimensionVariantError(f"variant missing {missing}")
    value = record["value"]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise DimensionVariantError("variant value must be a number")
    if not math.isfinite(value):
        raise DimensionVariantError("variant value must be finite")
    if record["unit"] not in UNITS:
        raise DimensionVariantError(f"variant unit {record['unit']!r} is not mm, in, or deg")
    if record["provenance"] not in PROVENANCE:
        raise DimensionVariantError(f"variant provenance {record['provenance']!r} is not allowed")
    if not isinstance(record["source"], str) or not record["source"].strip():
        raise DimensionVariantError("variant source must be a non-empty string")
    if not isinstance(record["starting"], bool):
        raise DimensionVariantError("variant starting must be true or false")


def require_variants(quantity: object, name: str) -> list[dict[str, Any]]:
    """Return the variant list. A bare number is refused."""
    if not isinstance(quantity, list) or not quantity:
        raise DimensionVariantError(f"{name} is not a variant list")
    for record in quantity:
        _check_variant(record)
    starts = [record for record in quantity if record["starting"]]
    if len(starts) > 1:
        raise DimensionVariantError(f"{name} has more than one starting variant")
    return quantity


def starting_variant(quantity: object, name: str) -> dict[str, Any]:
    """The one starting variant. No starting variant is a refusal, not a default."""
    records = require_variants(quantity, name)
    starts = [record for record in records if record["starting"]]
    if len(starts) != 1:
        raise DimensionVariantError(f"{name} has no starting variant")
    return starts[0]


def starting_value(quantity: object, name: str) -> float:
    """Numeric value of the starting variant."""
    return float(starting_variant(quantity, name)["value"])
