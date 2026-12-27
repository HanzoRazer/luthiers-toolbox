"""Scoped J-45 outline adapter and the G-code evidence gate for the acoustic generator.

Kept out of ``acoustic_body_generator`` so that file stays under its size ceiling.
"""

from __future__ import annotations

import math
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

    resolved = generator.resolved_j45
    if resolved is None:
        from ..instrument_geometry.body.j45_v5 import resolve_brunel_v5

        resolved = resolve_brunel_v5()
    payload = scoped_outline_payload(resolved, generator.style.value, generator.scale)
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


def canonical_j45_project_generator(project: object) -> "AcousticBodyGenerator":
    """Bind the canonical body delegate only to matching saved drawing geometry."""
    from ..instrument_geometry.body.j45_v5 import resolve_brunel_v5
    from ..instrument_geometry.datum import DatumContractError
    from ..schemas.instrument_project import InstrumentCategory
    from .acoustic_body_generator import AcousticBodyGenerator

    if getattr(project, "instrument_type", None) != InstrumentCategory.ACOUSTIC_GUITAR:
        raise DatumContractError("bad_variant", "J-45 requires an acoustic guitar project")
    spec = getattr(project, "spec", None)
    if getattr(spec, "model_id", None) != "j_45":
        raise DatumContractError("bad_variant", "J-45 requires the persisted j_45 slug")
    starting = starting_geometry_for_project(project)
    if starting is None or starting.source["status"] != "drawing":
        raise DatumContractError("bad_variant", "J-45 requires unchanged Brunel v5 geometry")
    return AcousticBodyGenerator.from_style("j45", resolved_j45=resolve_brunel_v5())


def emission_outline(generator: "AcousticBodyGenerator") -> "AcousticBodyResult":
    """The outline a G-code method may cut. Refuses synthetic and provisional J-45 input."""
    outline = generator.generate_outline()
    require_emittable_outline(outline.style, outline.provisional, outline.evidence_class)
    return outline


@dataclass(frozen=True)
class J45StartingGeometry:
    """Read-back of a new J-45 project. The mold field is a reference only.

    ``source`` says whether the stored geometry is still the drawing's or was
    edited on the project; an edited record is not drawing evidence.
    """

    outline: "AcousticBodyResult"
    vertex_count: int
    arc_count: int
    mold_cavity: dict
    source: dict

    def to_dict(self) -> dict:
        payload = self.outline.to_dict()
        payload["vertex_count"] = self.vertex_count
        payload["arc_count"] = self.arc_count
        payload["mold_cavity"] = self.mold_cavity
        payload["geometry_source"] = self.source
        return payload


def _starting_record(project: object | None) -> dict | None:
    if project is None:
        return None
    custom = getattr(project, "custom_data", None)
    if not isinstance(custom, dict):
        return None
    record = custom.get("j45_starting_geometry")
    if record is None:
        return None
    if not isinstance(record, dict):
        _bad_record("j45_starting_geometry is not an object")
    return record


def _bad_record(detail: str) -> None:
    from ..instrument_geometry.datum import DatumContractError

    raise DatumContractError("bad_stored_geometry", detail)


def _stored_number(record: dict, key: str, missing_code: str) -> float:
    """A finite number from the stored record; anything else is a contract error."""
    from ..instrument_geometry.datum import DatumContractError

    value = record.get(key)
    if value is None:
        raise DatumContractError(missing_code, key)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        _bad_record(f"{key} is not a finite number")
    return float(value)


def _stored_vertices(record: dict) -> tuple:
    from ..instrument_geometry.body.j45_datum import ArcVertex

    items = record.get("finished_perimeter_mm")
    if not isinstance(items, list) or not items:
        _bad_record("finished_perimeter_mm is not a list of vertices")
    vertices = []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            _bad_record(f"finished_perimeter_mm[{index}] is not an object")
        keys = ("x_mm", "y_mm", "bulge")
        x, y, bulge = (_stored_number(item, k, "bad_stored_geometry") for k in keys)
        vertices.append(ArcVertex(x, y, bulge))
    return tuple(vertices)


def _geometry_source(record: dict) -> dict:
    """Compare the stored geometry with what the drawing seeds today."""
    from ..instrument_geometry.body.j45_v5 import (
        BRUNEL_V5_REVISION,
        STARTING_GEOMETRY_FIELDS,
        j45_v5_project_record,
    )

    seeded = j45_v5_project_record()
    edited = [key for key in STARTING_GEOMETRY_FIELDS if record.get(key) != seeded[key]]
    return {
        "revision": BRUNEL_V5_REVISION,
        "status": "edited_from_drawing" if edited else "drawing",
        "edited_fields": edited,
    }


def _label_edit(outline: "AcousticBodyResult", source: dict, mold_cavity: dict) -> None:
    """An edited record keeps the drawing as provenance but is not drawing evidence."""
    from ..instrument_geometry.datum import EvidenceClass

    mold_cavity["source_status"] = source["status"]
    if not source["edited_fields"]:
        return
    outline.evidence_class = EvidenceClass.PROVISIONAL.value
    outline.provisional = True
    outline.notes.append(
        f"Edited on the project from {source['revision']} ({', '.join(source['edited_fields'])}); "
        "not drawing evidence."
    )


def starting_geometry_for_project(project: object | None) -> J45StartingGeometry | None:
    """Resolve a new J-45 from the perimeter stored on the project.

    A project with no starting-geometry record is left alone, including saved
    projects and every other body style. A malformed record raises DatumContractError.
    """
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
    center = (
        _stored_number(record, "soundhole_center_x_mm", "missing_center"),
        _stored_number(record, "soundhole_center_y_mm", "missing_center"),
    )
    diameter = _stored_number(record, "soundhole_diameter_mm", "bad_diameter")
    neck = _stored_number(record, "depth_neck_mm", "missing_calibration")
    tail = _stored_number(record, "depth_tail_mm", "missing_calibration")
    resolved = resolve_stored_perimeter(_stored_vertices(record), center, diameter)
    from .acoustic_body_generator import AcousticBodyGenerator

    # Outline only. This read-back writes no program, so it takes no spindle speed.
    outline = AcousticBodyGenerator.from_style("j45", resolved_j45=resolved).generate_outline()
    outline.depth_neck_mm = neck
    outline.depth_endblock_mm = tail
    source = _geometry_source(record)
    mold_cavity = mold_cavity_reference(resolved)
    _label_edit(outline, source, mold_cavity)
    return J45StartingGeometry(
        outline=outline,
        vertex_count=len(resolved.perimeter.segments),
        arc_count=arc_count(resolved),
        mold_cavity=mold_cavity,
        source=source,
    )


def mould_review_for_project(geometry: J45StartingGeometry) -> dict:
    """Preview the same canonical J-45 fixture used by the existing mould program.

    A project edit is not authorized to inherit the plan's fixture. This function
    never makes a program, modifies the project, or admits geometry evidence.
    """
    blocked = {
        "status": "blocked",
        "operation": "mould_review",
        "instrument_model_id": "j_45",
        "emission_allowed": False,
    }
    if geometry.source.get("status") != "drawing":
        return {**blocked, "reason": "The saved project is edited; its mould fixture requires review."}
    from ..instrument_geometry.body.j45_mould import (
        HOLE_DIAMETER_MM, SIDES, build_half,
    )
    from ..instrument_geometry.body.j45_v5 import (
        mold_cavity_reference, resolve_brunel_v5,
    )
    from ..instrument_geometry.datum import DatumContractError

    try:
        resolved = resolve_brunel_v5()
        canonical = mold_cavity_reference(resolved)
        if (geometry.mold_cavity.get("vertices_mm") != canonical["vertices_mm"]
                or geometry.mold_cavity.get("revision") != canonical["revision"]):
            return {**blocked, "reason": "The saved cavity does not match the canonical drawing."}
        halves = [build_half(resolved, side) for side in SIDES]
    except DatumContractError as exc:
        return {**blocked, "reason": str(exc)}

    # Presentation bounds only: part geometry and hole locations come from the
    # existing builder, not from this adapter or from the client.
    points = [point for half in halves for point in half.part]
    min_x, max_x = min(p[0] for p in points), max(p[0] for p in points)
    min_y, max_y = min(p[1] for p in points), max(p[1] for p in points)
    return {
        "status": "available",
        "operation": "mould_review",
        "instrument_model_id": "j_45",
        "source_revision": canonical["revision"],
        "emission_allowed": False,
        "units": "mm",
        "datum": "neck_end_centerline; +X bass; +Y tail",
        "clearance_mm": canonical["clearance_mm"],
        "cavity_width_mm": canonical["width_mm"],
        "cavity_length_mm": canonical["length_mm"],
        "hole_diameter_mm": HOLE_DIAMETER_MM,
        "view_box_mm": [min_x - 5, min_y - 5, max_x - min_x + 10, max_y - min_y + 10],
        "halves": [
            {"side": half.side, "part": half.part, "cavity": half.cavity,
             "holes": half.holes, "width_mm": half.width_mm,
             "length_mm": half.length_mm}
            for half in halves
        ],
    }
