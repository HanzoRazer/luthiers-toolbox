"""Brunel 2009 v5 finished perimeter as the starting geometry for a new J-45.

The record's coordinates already include the drawing's Y reflection, so the
only hop is inches to millimetres. The legacy chord outline is left in place.
The 1/8 inch inset line is not loaded. The mould-half program is the first
reader of the cavity reference this module returns. J-D6 (Ross, 2026-12-12)
fixes that reference: the mould inside is this outline, with no clearance,
kerf, or trim. Tolerance and construction are still unset, so the reference
does not admit evidence.
"""

from __future__ import annotations

import json
from pathlib import Path

from ..datum import (
    MM_PER_INCH,
    DatumContractError,
    EvidenceClass,
    FeatureRole,
    Frame,
    LinearUnits,
    apply_length,
    identity,
    unit_change,
)
from .j45_datum import (
    J45_VARIANT,
    NECK_END_ORIGIN,
    ArcVertex,
    Calibration,
    J45PerimeterSource,
    J45SoundholeSource,
    ResolvedJ45,
    perimeter_bounds,
    resolve_j45,
)

# J-D6. The plan outline's arc extents, stated to 0.001 mm.
MOULD_CAVITY_WIDTH_MM = 405.314
MOULD_CAVITY_LENGTH_MM = 511.175

BRUNEL_V5_REVISION = "brunel-2009-v5"
J45_STARTING_GEOMETRY_KEY = "j45_starting_geometry"
# The geometry fields of the project record. A project whose values differ
# from what the drawing seeds is an edit, not drawing evidence.
STARTING_GEOMETRY_FIELDS = (
    "finished_perimeter_mm",
    "soundhole_center_x_mm",
    "soundhole_center_y_mm",
    "soundhole_diameter_mm",
    "depth_neck_mm",
    "depth_tail_mm",
)
_AUTHORITY_ID = "brunel-2009-j45-dims"
_CALIBRATION_ID = "inch-primary-drawing"
_SPEC_NAME = "gibson_j45_brunel_v5.json"
_DRAWING_FRAME = Frame(
    "brunel_v5_inch", LinearUnits.INCH, "neck_end_on_centerline", "+X_bass", "+Y_tail",
)
_MILLIMETRE_FRAME = Frame(
    "brunel_v5_mm", LinearUnits.MILLIMETRE, NECK_END_ORIGIN, "+X_bass", "+Y_tail",
)
_PROJECT_FRAME = Frame(
    "project_j45_mm", LinearUnits.MILLIMETRE, NECK_END_ORIGIN, "+X_bass", "+Y_tail",
)


def _spec_path() -> Path:
    return Path(__file__).resolve().parents[1] / "specs" / _SPEC_NAME


def load_brunel_v5_record() -> dict:
    return json.loads(_spec_path().read_text(encoding="utf-8"))


def _finished_contour(record: dict) -> dict:
    contours = [item for item in record.get("contours", []) if item.get("role") == "finished_perimeter"]
    if len(contours) != 1:
        raise DatumContractError("bad_frame", "finished perimeter")
    contour = contours[0]
    points = contour.get("points") or []
    if contour.get("closed") is not True or len(points) != 30:
        raise DatumContractError("open_profile", "finished perimeter")
    arcs = sum(1 for point in points if abs(float(point["bulge"])) > 1e-15)
    if arcs != 28:
        raise DatumContractError("open_profile", "arc count")
    return contour


def _soundhole_inches(record: dict) -> tuple[float, float, float]:
    hole = record.get("features", {}).get("soundhole") or {}
    if hole.get("on_centerline") is not True:
        raise DatumContractError("missing_center", "soundhole")
    center_x = float(hole["x"])
    center_y = float(hole["y"])
    diameter = float(hole["dia_in"])
    if center_x != 0.0 or diameter <= 0.0:
        raise DatumContractError("bad_diameter", "soundhole")
    return center_x, center_y, diameter


def brunel_v5_sources() -> tuple[J45PerimeterSource, J45SoundholeSource]:
    """Drawing-frame sources. Evidence is the drawing, not a synthetic fixture."""
    record = load_brunel_v5_record()
    contour = _finished_contour(record)
    center_x, center_y, diameter = _soundhole_inches(record)
    calibration = Calibration(_CALIBRATION_ID)
    locator = f"app/instrument_geometry/specs/{_SPEC_NAME}"
    vertices = tuple(
        ArcVertex(float(point["x"]), float(point["y"]), float(point["bulge"]))
        for point in contour["points"]
    )
    perimeter = J45PerimeterSource(
        variant=J45_VARIANT,
        revision=BRUNEL_V5_REVISION,
        locator=locator,
        frame=_DRAWING_FRAME,
        role=FeatureRole.FINISHED_OUTSIDE,
        evidence_class=EvidenceClass.DRAWING,
        vertices=vertices,
        authority_id=_AUTHORITY_ID,
        calibration=calibration,
    )
    soundhole = J45SoundholeSource(
        variant=J45_VARIANT,
        revision=BRUNEL_V5_REVISION,
        locator=locator,
        frame=_DRAWING_FRAME,
        role=FeatureRole.SOUNDHOLE,
        evidence_class=EvidenceClass.DRAWING,
        center_x=center_x,
        center_y=center_y,
        diameter=diameter,
        authority_id=_AUTHORITY_ID,
        calibration=calibration,
    )
    return perimeter, soundhole


def inch_to_millimetre_hop():
    """The single unit hop. It does not reflect the drawing again."""
    return unit_change(_DRAWING_FRAME, _MILLIMETRE_FRAME, "inch-to-mm")


def resolve_brunel_v5() -> ResolvedJ45:
    perimeter, soundhole = brunel_v5_sources()
    return resolve_j45(perimeter, soundhole, (inch_to_millimetre_hop(),))


def brunel_v5_depths_mm() -> tuple[float, float]:
    """Neck-end and tail depth through the same inch-to-millimetre hop."""
    record = load_brunel_v5_record()
    depth = record["body_depth"]
    hop = inch_to_millimetre_hop()
    return (
        apply_length(hop, float(depth["neck_end_in"])),
        apply_length(hop, float(depth["tail_in"])),
    )


def segment_records(resolved: ResolvedJ45) -> list[dict[str, float]]:
    return [
        {"x_mm": segment.start[0], "y_mm": segment.start[1], "bulge": segment.bulge}
        for segment in resolved.perimeter.segments
    ]


def arc_count(resolved: ResolvedJ45) -> int:
    return sum(1 for segment in resolved.perimeter.segments if abs(segment.bulge) > 1e-15)


def mold_cavity_reference(resolved: ResolvedJ45) -> dict:
    """J-D6: the mould inside is this finished perimeter, and nothing else.

    An inside cut places the cutter center one tool radius inside the outline.
    Cut direction is required when a program is made, and this reference does
    not choose one. The blank's outer edge stays stock. Tolerance and
    construction are unset, so nothing here admits coupon evidence.
    """
    vertices = segment_records(resolved)
    bounds = perimeter_bounds(resolved.perimeter)
    return {
        "role": "mold_cavity_reference",
        "perimeter_role": FeatureRole.FINISHED_OUTSIDE.value,
        "revision": resolved.revision,
        "closed": True,
        "vertex_count": len(vertices),
        "arc_count": arc_count(resolved),
        "vertices_mm": vertices,
        "includes_inset": False,
        "consumer": None,
        "width_mm": bounds["max_x"] - bounds["min_x"],
        "length_mm": bounds["max_y"] - bounds["min_y"],
        "clearance_mm": 0.0,
        "kerf_allowance_mm": 0.0,
        "trim_allowance_mm": 0.0,
        "cut_side": "inside",
        "cutter_center": "-r",
        "cut_direction_required": True,
        "outer_edge": "stock",
        "acceptance_width_mm": MOULD_CAVITY_WIDTH_MM,
        "acceptance_length_mm": MOULD_CAVITY_LENGTH_MM,
        "acceptance_tolerance_mm": None,
        "construction": None,
        "admits_evidence": None,
        "note": (
            "J-D6 (Ross 2026-12-12): the mould inside is the plan outline exactly. "
            "No clearance, kerf, or trim. Inside cut, cutter center at -r. "
            "cut_direction is required when a program is made. The outer edge stays stock. "
            "A measured cavity of 405.314 x 511.175 mm, each axis within a tolerance "
            "that is not named, would admit the outline as COUPON evidence. "
            "Construction is not set. The mould-half program reads this reference "
            "and does not admit evidence."
        ),
    }


def j45_v5_project_record() -> dict:
    """Copy the resolved perimeter onto a new project's custom data.

    Kept off BodyConfig so the project schema file stays at its size baseline.
    Later edits stay in this record.
    """
    resolved = resolve_brunel_v5()
    neck_mm, tail_mm = brunel_v5_depths_mm()
    center = resolved.soundhole.center
    return {
        "revision": resolved.revision,
        "finished_perimeter_mm": segment_records(resolved),
        "soundhole_center_x_mm": center[0],
        "soundhole_center_y_mm": center[1],
        "soundhole_diameter_mm": resolved.soundhole.diameter,
        "depth_neck_mm": neck_mm,
        "depth_tail_mm": tail_mm,
    }


def resolve_stored_perimeter(
    vertices: tuple[ArcVertex, ...],
    center: tuple[float, float],
    diameter: float,
) -> ResolvedJ45:
    """Resolve millimetre vertices already stored on a project. No second unit hop."""
    calibration = Calibration(_CALIBRATION_ID)
    locator = "project.custom_data.j45_starting_geometry"
    perimeter = J45PerimeterSource(
        variant=J45_VARIANT,
        revision=BRUNEL_V5_REVISION,
        locator=locator,
        frame=_PROJECT_FRAME,
        role=FeatureRole.FINISHED_OUTSIDE,
        evidence_class=EvidenceClass.DRAWING,
        vertices=vertices,
        authority_id=_AUTHORITY_ID,
        calibration=calibration,
    )
    soundhole = J45SoundholeSource(
        variant=J45_VARIANT,
        revision=BRUNEL_V5_REVISION,
        locator=locator,
        frame=_PROJECT_FRAME,
        role=FeatureRole.SOUNDHOLE,
        evidence_class=EvidenceClass.DRAWING,
        center_x=center[0],
        center_y=center[1],
        diameter=diameter,
        authority_id=_AUTHORITY_ID,
        calibration=calibration,
    )
    return resolve_j45(perimeter, soundhole, (identity(_PROJECT_FRAME, "project-mm"),))


def inches_from_mm(length_mm: float) -> float:
    return length_mm / MM_PER_INCH
