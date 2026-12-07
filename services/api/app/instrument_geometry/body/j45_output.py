"""Preview payload, offsets, and the G-code evidence gate for scoped J-45 output.

The resolver lives in ``j45_datum``. This module turns a resolved J-45 into a
preview and decides whether a J-45 outline may reach a G-code emitter. No
evidence class is accepted for emission yet: drawing and coupon acceptance are
still open, so every J-45 outline (legacy or scoped) is preview only.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from ..datum import DatumContractError, EvidenceClass
from .j45_datum import J45_VARIANT, ResolvedJ45, perimeter_bounds, sample_perimeter


PROVISIONAL_J45_NOTE = (
    "PROVISIONAL: J-45 preview uses the chord outline and a bounding-box "
    "soundhole. Drawing center and finished arcs are not in this preview."
)
# Largest sagitta between a finished arc and a preview chord.
PREVIEW_CHORD_ERROR_MM = 0.05
# Evidence classes allowed to reach a J-45 G-code emitter. Empty until a
# drawing or coupon acceptance exists; synthetic fixtures never qualify.
EMITTABLE_J45_EVIDENCE: frozenset[EvidenceClass] = frozenset()


@dataclass(frozen=True)
class ScopedOutlinePayload:
    points: tuple[tuple[float, float], ...]
    soundhole_center: tuple[float, float]
    soundhole_diameter_mm: float
    width_mm: float
    length_mm: float
    centroid: tuple[float, float]
    bounding_box: dict[str, float]
    evidence_class: EvidenceClass
    notes: tuple[str, ...]


def legacy_j45_provisional_notes(style_value: str) -> list[str]:
    if style_value != J45_VARIANT:
        return []
    return [PROVISIONAL_J45_NOTE]


def legacy_j45_evidence_class(style_value: str) -> str | None:
    """The unresolved J-45 chord outline is provisional; other styles carry no evidence record."""
    return EvidenceClass.PROVISIONAL.value if style_value == J45_VARIANT else None


def require_emittable_outline(style_value: str, provisional: bool, evidence_class: str | None) -> None:
    """Refuse a J-45 outline that is not manufacturing evidence. Preview stays allowed."""
    if provisional:
        raise DatumContractError("provisional_evidence", f"{style_value} outline is preview only")
    if style_value != J45_VARIANT:
        return
    allowed = {item.value for item in EMITTABLE_J45_EVIDENCE}
    if evidence_class not in allowed:
        raise DatumContractError(
            "provisional_evidence", f"J-45 {evidence_class or 'unclassified'} outline cannot emit G-code",
        )


def _area_centroid(points: tuple[tuple[float, float], ...]) -> tuple[float, float]:
    twice_area = cx = cy = 0.0
    for index, (x0, y0) in enumerate(points):
        x1, y1 = points[(index + 1) % len(points)]
        cross = x0 * y1 - x1 * y0
        twice_area += cross
        cx += (x0 + x1) * cross
        cy += (y0 + y1) * cross
    if abs(twice_area) <= 1e-12:
        raise DatumContractError("open_profile", "outline has no area")
    return (cx / (3.0 * twice_area), cy / (3.0 * twice_area))


def scoped_outline_payload(resolved: ResolvedJ45, style_value: str, scale: float) -> ScopedOutlinePayload:
    """Sample finished arcs within PREVIEW_CHORD_ERROR_MM; bounds are exact arc extents."""
    if style_value != J45_VARIANT:
        raise DatumContractError("bad_variant", style_value)
    if scale != 1.0:
        raise DatumContractError("extra_scale", "generator scale is not applied to scoped J-45 geometry")
    points = sample_perimeter(resolved.perimeter, PREVIEW_CHORD_ERROR_MM)
    bounds = perimeter_bounds(resolved.perimeter)
    evidence = resolved.evidence_class
    return ScopedOutlinePayload(
        points=points,
        soundhole_center=resolved.soundhole.center,
        soundhole_diameter_mm=resolved.soundhole.diameter,
        width_mm=bounds["max_x"] - bounds["min_x"],
        length_mm=bounds["max_y"] - bounds["min_y"],
        centroid=_area_centroid(points),
        bounding_box=bounds,
        evidence_class=evidence,
        notes=(
            f"Scoped J-45 {evidence.value} revision {resolved.revision}. Not manufacturing output.",
            "Finished edge only. Cutter compensation is not applied.",
            "Soundhole center is the resolved datum, not the bounding-box estimate.",
            f"Arcs sampled within {PREVIEW_CHORD_ERROR_MM} mm chord error; bounds are exact arc extents.",
            "Centroid is the area centroid of the sampled outline.",
        ),
    )


def _require_finite(*values: float) -> None:
    if not all(isinstance(value, (int, float)) and math.isfinite(value) for value in values):
        raise DatumContractError("nonfinite", "offset input")


def offset_line_point(
    start: tuple[float, float],
    end: tuple[float, float],
    point: tuple[float, float],
    distance: float,
    side: str,
) -> tuple[float, float]:
    """Move a point off a CCW finished edge. Outside is to the right of travel."""
    _require_finite(*start, *end, *point, distance)
    if distance <= 0.0:
        raise DatumContractError("bad_diameter", "offset distance")
    length = math.hypot(end[0] - start[0], end[1] - start[1])
    if not math.isfinite(length):
        raise DatumContractError("nonfinite", "offset line length")
    if length <= 1e-12:
        raise DatumContractError("open_profile", "offset line")
    right = ((end[1] - start[1]) / length, (start[0] - end[0]) / length)
    if side == "outside":
        normal = right
    elif side == "inside":
        normal = (-right[0], -right[1])
    else:
        raise DatumContractError("bad_frame", side)
    moved = (point[0] + normal[0] * distance, point[1] + normal[1] * distance)
    if not all(math.isfinite(value) for value in moved):
        raise DatumContractError("nonfinite", "line offset result")
    return moved


def offset_circle(
    center: tuple[float, float], diameter: float, distance: float, side: str,
) -> tuple[tuple[float, float], float]:
    """Keep the center. Outside grows the diameter and inside shrinks it."""
    _require_finite(*center, diameter, distance)
    if distance <= 0.0 or diameter <= 0.0:
        raise DatumContractError("bad_diameter", "circle offset")
    if side == "outside":
        updated = diameter + 2.0 * distance
    elif side == "inside":
        updated = diameter - 2.0 * distance
    else:
        raise DatumContractError("bad_frame", side)
    if not math.isfinite(updated):
        raise DatumContractError("nonfinite", "circle offset result")
    if updated <= 0.0:
        raise DatumContractError("bad_diameter", "circle offset collapses")
    return center, updated
