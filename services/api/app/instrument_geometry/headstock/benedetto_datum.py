"""Scoped Benedetto headstock face records.

Synthetic evidence is the only class this resolver accepts. The supplied
hops are applied as given: the outline is not re-centered, and the nut
annotation is not used as a scale.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from ..datum import (
    DatumContractError,
    DirectedTransform,
    EvidenceClass,
    FeatureRole,
    Frame,
    LinearUnits,
    Provenance,
    apply_length,
    apply_point,
    compose,
    unit_factor,
)

_PLACEMENT_TOLERANCE_MM = 1e-6
_ACCEPTED_EVIDENCE = frozenset({EvidenceClass.SYNTHETIC})
# Feature ids the validation DXF writes on its own. A source feature may not use one,
# so every serialized LTB_FEATURE value names exactly one entity.
OUTLINE_ID = "outline"
NUT_ID = "nut"
NUT_SPAN_ID = "nut-span"
LEGEND_ID = "legend"
RESERVED_FEATURE_IDS = frozenset({OUTLINE_ID, NUT_ID, NUT_SPAN_ID, LEGEND_ID})


@dataclass(frozen=True)
class OutlineVertex:
    point: tuple[float, float]
    kind: str = "line"


@dataclass(frozen=True)
class TunerSpec:
    feature_id: str
    side: str
    center: tuple[float, float]
    diameter: float


@dataclass(frozen=True)
class BenedettoSource:
    instrument: str
    variant: str
    revision: str
    locator: str
    frame: Frame
    evidence_class: EvidenceClass
    nut_bass: tuple[float, float]
    nut_treble: tuple[float, float]
    outline: tuple[OutlineVertex, ...]
    tuners: tuple[TunerSpec, ...]
    fiducial_id: str
    fiducial: tuple[float, float]
    hops: tuple[DirectedTransform, ...]


@dataclass(frozen=True)
class ResolvedTuner:
    feature_id: str
    side: str
    center_mm: tuple[float, float]
    diameter_mm: float
    radius_mm: float
    provenance: Provenance


@dataclass(frozen=True)
class ResolvedBenedetto:
    instrument: str
    variant: str
    outline_mm: tuple[tuple[float, float], ...]
    nut_bass_mm: tuple[float, float]
    nut_treble_mm: tuple[float, float]
    nut_span_mm: float
    tuners: tuple[ResolvedTuner, ...]
    fiducial_id: str
    fiducial_mm: tuple[float, float]
    export_frame: Frame
    evidence_class: EvidenceClass
    provenance: tuple[Provenance, ...]


def resolve_benedetto(source: BenedettoSource) -> ResolvedBenedetto:
    """Resolve a synthetic face record into the nut-centered millimetre frame."""
    _require_identity(source)
    composed, export_frame = _compose_export(source)
    outline = _place_outline(source, composed)
    nut_bass, nut_treble, span = _place_nut(source, composed)
    tuners = _place_tuners(source, composed)
    fiducial = _place_fiducial(source, composed)
    provenance = _provenance(source, composed.transform_id) + tuple(
        tuner.provenance for tuner in tuners
    )
    return ResolvedBenedetto(
        instrument=source.instrument,
        variant=source.variant,
        outline_mm=outline,
        nut_bass_mm=nut_bass,
        nut_treble_mm=nut_treble,
        nut_span_mm=span,
        tuners=tuners,
        fiducial_id=source.fiducial_id,
        fiducial_mm=fiducial,
        export_frame=export_frame,
        evidence_class=source.evidence_class,
        provenance=provenance,
    )


def _require_identity(source: BenedettoSource) -> None:
    if source.instrument != "benedetto" or not source.variant:
        raise DatumContractError("bad_variant", source.instrument or source.variant)
    if not source.revision:
        raise DatumContractError("missing_revision", "revision")
    if not source.locator:
        raise DatumContractError("missing_locator", "locator")
    if source.evidence_class not in _ACCEPTED_EVIDENCE:
        code = (
            "provisional_evidence"
            if source.evidence_class in {EvidenceClass.PROVISIONAL, EvidenceClass.SOURCE_CANDIDATE}
            else "evidence_not_accepted"
        )
        raise DatumContractError(code, source.evidence_class.value)
    if not source.fiducial_id:
        raise DatumContractError("missing_fiducial", "fiducial")
    if source.fiducial_id in RESERVED_FEATURE_IDS:
        raise DatumContractError("duplicate_feature", source.fiducial_id)


def _compose_export(source: BenedettoSource) -> tuple[DirectedTransform, Frame]:
    if len(source.hops) != 2:
        raise DatumContractError("broken_chain", "expected source, nut, and export hops")
    composed = compose(source.hops, "benedetto-to-export")
    drawing, export = source.hops
    _require_drawing_hop(drawing)
    _require_export_identity(export, drawing.destination)
    if source.frame != drawing.source:
        raise DatumContractError("bad_frame", "source frame metadata")
    return composed, export.destination


def _require_drawing_hop(hop: DirectedTransform) -> None:
    """Source +X stays treble. Neck-ward source Y becomes tip-ward export Y."""
    destination = hop.destination
    if destination.units is not LinearUnits.MILLIMETRE or destination.origin_name != "nut_midpoint":
        raise DatumContractError("bad_frame", "nut frame")
    if hop.source.x_axis != "treble" or destination.x_axis != "treble":
        raise DatumContractError("axis_conflict", "x")
    if hop.source.y_axis != "toward_neck" or destination.y_axis != "toward_tip":
        raise DatumContractError("axis_conflict", "y")
    scale = unit_factor(hop.source.units, destination.units)
    tolerance = 1e-9 * max(1.0, scale)
    flipped = abs(hop.a11 - scale) <= tolerance and abs(hop.a22 + scale) <= tolerance
    orthogonal = abs(hop.a12) <= tolerance and abs(hop.a21) <= tolerance
    if not flipped or not orthogonal or not hop.declares_reflection:
        raise DatumContractError("axis_conflict", hop.transform_id)


def _require_export_identity(hop: DirectedTransform, nut_frame: Frame) -> None:
    destination = hop.destination
    same_axes = (
        destination.units,
        destination.origin_name,
        destination.x_axis,
        destination.y_axis,
    ) == (nut_frame.units, nut_frame.origin_name, nut_frame.x_axis, nut_frame.y_axis)
    identity = (
        abs(hop.a11 - 1.0) <= 1e-12
        and abs(hop.a22 - 1.0) <= 1e-12
        and abs(hop.a12) <= 1e-12
        and abs(hop.a21) <= 1e-12
        and abs(hop.tx) <= 1e-12
        and abs(hop.ty) <= 1e-12
        and not hop.declares_reflection
        and not hop.applies_unit_conversion
    )
    if hop.source != nut_frame or destination.frame_id == nut_frame.frame_id or not same_axes:
        raise DatumContractError("bad_frame", "export frame")
    if not identity:
        raise DatumContractError("extra_scale", hop.transform_id)


def _place_outline(source: BenedettoSource, transform: DirectedTransform) -> tuple[tuple[float, float], ...]:
    placed: list[tuple[float, float]] = []
    for vertex in source.outline:
        if vertex.kind != "line":
            raise DatumContractError("unsupported_entity", vertex.kind or "outline")
        placed.append(apply_point(transform, vertex.point))
    if len(placed) < 3:
        raise DatumContractError("open_profile", "outline")
    if placed[0] == placed[-1]:
        raise DatumContractError("open_profile", "repeated close vertex")
    for index, point in enumerate(placed):
        if math.dist(point, placed[(index + 1) % len(placed)]) <= _PLACEMENT_TOLERANCE_MM:
            raise DatumContractError("open_profile", "zero-length segment")
    return tuple(placed)


def _place_nut(
    source: BenedettoSource, transform: DirectedTransform,
) -> tuple[tuple[float, float], tuple[float, float], float]:
    bass = apply_point(transform, source.nut_bass)
    treble = apply_point(transform, source.nut_treble)
    midpoint = ((bass[0] + treble[0]) / 2.0, (bass[1] + treble[1]) / 2.0)
    on_origin = abs(midpoint[0]) <= _PLACEMENT_TOLERANCE_MM and abs(midpoint[1]) <= _PLACEMENT_TOLERANCE_MM
    on_axis = abs(bass[1]) <= _PLACEMENT_TOLERANCE_MM and abs(treble[1]) <= _PLACEMENT_TOLERANCE_MM
    if not on_origin or not on_axis:
        raise DatumContractError("nut_frame", "nut endpoints")
    if not bass[0] < 0.0 < treble[0]:
        raise DatumContractError("side_identity", "nut")
    return bass, treble, math.dist(bass, treble)


def _place_tuners(source: BenedettoSource, transform: DirectedTransform) -> tuple[ResolvedTuner, ...]:
    if len(source.tuners) != 6:
        raise DatumContractError("tuner_count", str(len(source.tuners)))
    seen_ids: set[str] = set(RESERVED_FEATURE_IDS) | {source.fiducial_id}
    seen_centers: set[tuple[float, float]] = set()
    resolved: list[ResolvedTuner] = []
    for tuner in source.tuners:
        _require_tuner_identity(tuner, seen_ids, seen_centers)
        center = apply_point(transform, tuner.center)
        if tuner.side == "bass" and center[0] >= 0.0:
            raise DatumContractError("side_identity", tuner.feature_id)
        if tuner.side == "treble" and center[0] <= 0.0:
            raise DatumContractError("side_identity", tuner.feature_id)
        diameter = apply_length(transform, tuner.diameter)
        if diameter <= 0.0:
            raise DatumContractError("bad_diameter", tuner.feature_id)
        resolved.append(ResolvedTuner(
            feature_id=tuner.feature_id,
            side=tuner.side,
            center_mm=center,
            diameter_mm=diameter,
            radius_mm=diameter / 2.0,
            provenance=_feature_provenance(source, tuner.feature_id, FeatureRole.TUNER, transform.transform_id),
        ))
    if sum(item.side == "bass" for item in resolved) != 3:
        raise DatumContractError("tuner_count", "banks")
    return tuple(resolved)


def _require_tuner_identity(
    tuner: TunerSpec, seen_ids: set[str], seen_centers: set[tuple[float, float]],
) -> None:
    if tuner.side not in {"bass", "treble"}:
        raise DatumContractError("side_identity", tuner.feature_id or tuner.side)
    if not tuner.feature_id or tuner.feature_id in seen_ids:
        raise DatumContractError("duplicate_tuner", tuner.feature_id or "tuner")
    if tuner.diameter <= 0.0:
        raise DatumContractError("bad_diameter", tuner.feature_id)
    if tuner.center in seen_centers:
        raise DatumContractError("duplicate_tuner", tuner.feature_id)
    seen_ids.add(tuner.feature_id)
    seen_centers.add(tuner.center)


def _place_fiducial(source: BenedettoSource, transform: DirectedTransform) -> tuple[float, float]:
    placed = apply_point(transform, source.fiducial)
    if abs(placed[0]) <= _PLACEMENT_TOLERANCE_MM:
        raise DatumContractError("symmetric_reference", source.fiducial_id)
    return placed


def _provenance(source: BenedettoSource, transform_id: str) -> tuple[Provenance, ...]:
    records = [
        _feature_provenance(source, OUTLINE_ID, FeatureRole.HEADSTOCK_OUTLINE, transform_id),
        _feature_provenance(source, NUT_ID, FeatureRole.NUT, transform_id),
        _feature_provenance(source, source.fiducial_id, FeatureRole.FIDUCIAL, transform_id),
    ]
    return tuple(records)


def _feature_provenance(
    source: BenedettoSource, feature_id: str, role: FeatureRole, transform_id: str,
) -> Provenance:
    return Provenance(
        input_id=feature_id,
        revision=source.revision,
        locator=source.locator,
        feature_role=role,
        evidence_class=source.evidence_class,
        transform_ids=(transform_id,),
        validation_stage="software",
    )
