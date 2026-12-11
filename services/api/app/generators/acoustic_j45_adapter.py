"""Scoped J-45 outline adapter and the G-code evidence gate for the acoustic generator.

Kept out of ``acoustic_body_generator`` so that file stays under its size ceiling.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from ..instrument_geometry.body.j45_output import (
    EMITTABLE_J45_EVIDENCE,
    require_emittable_outline,
    scoped_outline_payload,
)

if TYPE_CHECKING:
    from .acoustic_body_generator import AcousticBodyGenerator, AcousticBodyResult


def scoped_j45_result(generator: "AcousticBodyGenerator") -> "AcousticBodyResult":
    """Use a resolved finished edge. Do not scale it or infer its soundhole."""
    from .acoustic_body_generator import AcousticBodyResult

    payload = scoped_outline_payload(generator.resolved_j45, generator.style.value, generator.scale)
    ref_specs = generator._get_reference_specs()
    return AcousticBodyResult(
        style=generator.style.value,
        width_mm=payload.width_mm,
        length_mm=payload.length_mm,
        points=list(payload.points),
        point_count=len(payload.points),
        centroid=payload.centroid,
        bounding_box=payload.bounding_box,
        scale_factor=1.0,
        soundhole_center=payload.soundhole_center,
        soundhole_diameter_mm=payload.soundhole_diameter_mm,
        depth_endblock_mm=ref_specs.depth_endblock_mm if ref_specs else 124.0,
        depth_neck_mm=ref_specs.depth_neck_mm if ref_specs else 105.0,
        notes=list(payload.notes),
        provisional=payload.evidence_class not in EMITTABLE_J45_EVIDENCE,
        evidence_class=payload.evidence_class.value,
    )


def emission_outline(generator: "AcousticBodyGenerator") -> "AcousticBodyResult":
    """The outline a G-code method may cut. Refuses synthetic and provisional J-45 input."""
    outline = generator.generate_outline()
    require_emittable_outline(outline.style, outline.provisional, outline.evidence_class)
    return outline


@dataclass(frozen=True)
class J45StartingGeometry:
    """Read-back of a new J-45 project. The mold field is a reference only."""

    outline: "AcousticBodyResult"
    vertex_count: int
    arc_count: int
    mold_cavity: dict

    def to_dict(self) -> dict:
        payload = self.outline.to_dict()
        payload["vertex_count"] = self.vertex_count
        payload["arc_count"] = self.arc_count
        payload["mold_cavity"] = self.mold_cavity
        return payload


def _starting_record(project: object | None) -> dict | None:
    if project is None:
        return None
    custom = getattr(project, "custom_data", None)
    if not isinstance(custom, dict):
        return None
    record = custom.get("j45_starting_geometry")
    if not isinstance(record, dict):
        return None
    return record


def starting_geometry_for_project(project: object | None) -> J45StartingGeometry | None:
    """Resolve a new J-45 from the perimeter stored on the project.

    A project with no starting-geometry record is left alone, including saved
    projects and every other body style. The public unscoped preview still
    uses the legacy chord outline.
    """
    from ..instrument_geometry.body.j45_datum import ArcVertex
    from ..instrument_geometry.body.j45_v5 import (
        BRUNEL_V5_REVISION,
        arc_count,
        mold_cavity_reference,
        resolve_stored_perimeter,
    )
    from ..instrument_geometry.datum import DatumContractError

    record = _starting_record(project)
    if record is None:
        return None
    body = getattr(project, "body_config", None)
    style = getattr(body, "acoustic_body_style_id", None)
    revision = record.get("revision")
    if revision != BRUNEL_V5_REVISION or style != "j45":
        raise DatumContractError("bad_variant", str(revision))
    center_x = record.get("soundhole_center_x_mm")
    center_y = record.get("soundhole_center_y_mm")
    diameter = record.get("soundhole_diameter_mm")
    neck = record.get("depth_neck_mm")
    tail = record.get("depth_tail_mm")
    if center_x is None or center_y is None:
        raise DatumContractError("missing_center", str(revision))
    if diameter is None:
        raise DatumContractError("bad_diameter", str(revision))
    if neck is None or tail is None:
        raise DatumContractError("missing_calibration", "body depth")
    vertices = tuple(
        ArcVertex(float(item["x_mm"]), float(item["y_mm"]), float(item["bulge"]))
        for item in record.get("finished_perimeter_mm") or []
    )
    resolved = resolve_stored_perimeter(vertices, (float(center_x), float(center_y)), float(diameter))
    from .acoustic_body_generator import AcousticBodyGenerator

    outline = AcousticBodyGenerator.from_style("j45", resolved_j45=resolved).generate_outline()
    outline.depth_neck_mm = float(neck)
    outline.depth_endblock_mm = float(tail)
    return J45StartingGeometry(
        outline=outline,
        vertex_count=len(resolved.perimeter.segments),
        arc_count=arc_count(resolved),
        mold_cavity=mold_cavity_reference(resolved),
    )
