"""Scoped J-45 perimeter and soundhole.

The stored outline is a source candidate. Scoped output needs a finished role,
a calibration, and a chain that ends on the neck-end centerline. It is not
manufacturing output and does not reconcile the 101.6 mm and 98 mm records.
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
    transformed_bulge,
    uniform_scale,
    unit_factor,
)
from .outlines import get_j45_arc_source


NECK_END_ORIGIN = "neck_end_centerline"
J45_VARIANT = "j45"
_ALLOWED_EVIDENCE = frozenset({EvidenceClass.SYNTHETIC})
PROVISIONAL_J45_NOTE = (
    "PROVISIONAL: J-45 preview uses the chord outline and a bounding-box "
    "soundhole. Drawing center and finished arcs are not in this preview."
)
_ANGLE_MARKS = (0.0, math.pi / 2.0, math.pi, -math.pi / 2.0)


@dataclass(frozen=True)
class ArcVertex:
    x: float
    y: float
    bulge: float


@dataclass(frozen=True)
class Calibration:
    calibration_id: str


@dataclass(frozen=True)
class J45PerimeterSource:
    variant: str
    revision: str
    locator: str
    frame: Frame
    role: FeatureRole
    evidence_class: EvidenceClass
    vertices: tuple[ArcVertex, ...]
    authority_id: str | None
    calibration: Calibration | None


@dataclass(frozen=True)
class J45SoundholeSource:
    variant: str
    revision: str
    locator: str
    frame: Frame
    role: FeatureRole
    evidence_class: EvidenceClass
    center_x: float | None
    center_y: float | None
    diameter: float | None
    authority_id: str | None
    calibration: Calibration | None


@dataclass(frozen=True)
class ResolvedSegment:
    start: tuple[float, float]
    end: tuple[float, float]
    bulge: float


@dataclass(frozen=True)
class ResolvedPerimeter:
    provenance: Provenance
    frame: Frame
    segments: tuple[ResolvedSegment, ...]


@dataclass(frozen=True)
class ResolvedSoundhole:
    provenance: Provenance
    frame: Frame
    center: tuple[float, float]
    diameter: float


@dataclass(frozen=True)
class ResolvedJ45:
    perimeter: ResolvedPerimeter
    soundhole: ResolvedSoundhole
    evidence_class: EvidenceClass
    revision: str
    variant: str


@dataclass(frozen=True)
class StationCrossing:
    station_axis: str
    station_value: float
    position: float
    travel_sign: int
    segment_index: int


@dataclass(frozen=True)
class ScopedOutlinePayload:
    points: tuple[tuple[float, float], ...]
    soundhole_center: tuple[float, float]
    soundhole_diameter_mm: float
    width_mm: float
    length_mm: float
    centroid: tuple[float, float]
    bounding_box: dict[str, float]
    notes: tuple[str, ...]


def legacy_j45_provisional_notes(style_value: str) -> list[str]:
    if style_value != J45_VARIANT:
        return []
    return [PROVISIONAL_J45_NOTE]


def stored_j45_perimeter_candidate() -> J45PerimeterSource:
    """The extracted outline. Authority and calibration are intentionally absent."""
    rows, association = get_j45_arc_source()
    if association != "vertex_to_next_including_close":
        raise DatumContractError("bad_frame", "bulge association is not the closing rule")
    vertices = tuple(ArcVertex(row[0], row[1], row[4]) for row in rows)
    return J45PerimeterSource(
        variant=J45_VARIANT,
        revision="ag_45_dxf_040409",
        locator="app/instrument_geometry/body/j45_bulge.py",
        frame=Frame(
            "j45_dxf_extraction", LinearUnits.MILLIMETRE,
            "dxf_extraction_origin", "+X", "+Y",
        ),
        role=FeatureRole.FINISHED_OUTSIDE,
        evidence_class=EvidenceClass.SOURCE_CANDIDATE,
        vertices=vertices,
        authority_id=None,
        calibration=None,
    )


def _known_revision(revision: str) -> None:
    if not revision or revision.strip().lower() == "unknown":
        raise DatumContractError("unknown_revision", revision or "")


def _require_records(
    perimeter: J45PerimeterSource,
    soundhole: J45SoundholeSource,
    hops: tuple[DirectedTransform, ...],
) -> None:
    if perimeter.variant != J45_VARIANT or soundhole.variant != J45_VARIANT:
        raise DatumContractError("bad_variant", perimeter.variant)
    if perimeter.revision != soundhole.revision:
        raise DatumContractError("unknown_revision", "perimeter and soundhole revisions differ")
    _known_revision(perimeter.revision)
    if not hops or hops[0].source.frame_id != perimeter.frame.frame_id:
        raise DatumContractError("bad_frame", "chain does not start at the perimeter frame")
    if soundhole.frame.frame_id != perimeter.frame.frame_id:
        raise DatumContractError("bad_frame", "soundhole frame does not match the perimeter")
    if hops[-1].destination.origin_name != NECK_END_ORIGIN:
        raise DatumContractError("bad_frame", "chain does not end on the neck-end centerline")


def _require_authority(perimeter: J45PerimeterSource, soundhole: J45SoundholeSource) -> None:
    if perimeter.role is not FeatureRole.FINISHED_OUTSIDE:
        code = "inset_substitution" if perimeter.role is FeatureRole.INSET else "missing_finished_role"
        raise DatumContractError(code, perimeter.role.value)
    if soundhole.role is not FeatureRole.SOUNDHOLE:
        raise DatumContractError("missing_finished_role", "soundhole role")
    for record in (perimeter, soundhole):
        if record.evidence_class not in _ALLOWED_EVIDENCE:
            raise DatumContractError("provisional_evidence", record.evidence_class.value)
        if not record.authority_id:
            raise DatumContractError("missing_authority", record.variant)
        if record.calibration is None or not record.calibration.calibration_id:
            raise DatumContractError("missing_calibration", record.variant)
    if soundhole.center_x is None or soundhole.center_y is None:
        raise DatumContractError("missing_center", soundhole.revision)
    if soundhole.diameter is None or not math.isfinite(soundhole.diameter) or soundhole.diameter <= 0.0:
        raise DatumContractError("bad_diameter", soundhole.revision)


def _require_mapping(perimeter: J45PerimeterSource, mapping: DirectedTransform) -> None:
    scale = uniform_scale(mapping)
    expected = unit_factor(perimeter.frame.units, mapping.destination.units)
    if abs(scale - expected) > 1e-9 * max(1.0, abs(expected)):
        raise DatumContractError("extra_scale", mapping.transform_id)
    if mapping.declares_reflection:
        raise DatumContractError("mirrored_fixture", mapping.transform_id)
    if mapping.destination.units is not LinearUnits.MILLIMETRE:
        raise DatumContractError("unit_mismatch", "scoped J-45 output is millimetres")


def arc_geometry(
    start: tuple[float, float], end: tuple[float, float], bulge: float,
) -> tuple[tuple[float, float], float, float, float]:
    """Return center, geometric radius, start angle, and signed sweep."""
    theta = 4.0 * math.atan(bulge)
    dx = end[0] - start[0]
    dy = end[1] - start[1]
    chord = math.hypot(dx, dy)
    half = math.sin(theta / 2.0)
    if chord <= 1e-12 or abs(half) <= 1e-12:
        raise DatumContractError("open_profile", "degenerate arc")
    radius = abs(chord / (2.0 * half))
    nx, ny = -dy / chord, dx / chord
    offset = (chord / (2.0 * half)) * math.cos(theta / 2.0)
    center = ((start[0] + end[0]) / 2.0 + nx * offset, (start[1] + end[1]) / 2.0 + ny * offset)
    start_angle = math.atan2(start[1] - center[1], start[0] - center[0])
    return center, radius, start_angle, theta


def _sweep_parameter(angle: float, start_angle: float, sweep: float) -> float | None:
    delta = math.atan2(math.sin(angle - start_angle), math.cos(angle - start_angle))
    if sweep >= 0.0 and delta < 0.0:
        delta += 2.0 * math.pi
    if sweep < 0.0 and delta > 0.0:
        delta -= 2.0 * math.pi
    if sweep == 0.0:
        return None
    parameter = delta / sweep
    if parameter < 0.0 or parameter >= 1.0:
        return None
    return parameter


def _line_crossing(
    start: tuple[float, float], end: tuple[float, float], station: float, axis: str,
) -> tuple[float, int] | None:
    if axis == "x":
        delta = end[0] - start[0]
        origin = start[0]
        other_start, other_end = start[1], end[1]
    else:
        delta = end[1] - start[1]
        origin = start[1]
        other_start, other_end = start[0], end[0]
    if abs(delta) <= 1e-12:
        return None
    parameter = (station - origin) / delta
    if parameter < 0.0 or parameter >= 1.0:
        return None
    position = other_start + parameter * (other_end - other_start)
    return position, (1 if delta > 0.0 else -1)


def _arc_crossings(
    segment: ResolvedSegment, station: float, axis: str, index: int,
) -> list[StationCrossing]:
    center, radius, start_angle, sweep = arc_geometry(segment.start, segment.end, segment.bulge)
    along = station - (center[0] if axis == "x" else center[1])
    discriminant = radius * radius - along * along
    if discriminant <= 1e-10:
        return []
    root = math.sqrt(discriminant)
    found: list[StationCrossing] = []
    for sign in (1.0, -1.0):
        if axis == "x":
            point = (station, center[1] + sign * root)
        else:
            point = (center[0] + sign * root, station)
        angle = math.atan2(point[1] - center[1], point[0] - center[0])
        if _sweep_parameter(angle, start_angle, sweep) is None:
            continue
        direction = 1.0 if sweep > 0.0 else -1.0
        tangent_x = direction * -math.sin(angle)
        tangent_y = direction * math.cos(angle)
        travel = tangent_x if axis == "x" else tangent_y
        if abs(travel) <= 1e-9:
            continue
        position = point[1] if axis == "x" else point[0]
        found.append(StationCrossing(axis, station, position, 1 if travel > 0.0 else -1, index))
    return found


def station_crossings(
    perimeter: ResolvedPerimeter, axis: str, value: float,
) -> tuple[StationCrossing, ...]:
    if axis not in {"x", "y"}:
        raise DatumContractError("bad_frame", axis)
    found: list[StationCrossing] = []
    for index, segment in enumerate(perimeter.segments):
        if abs(segment.bulge) <= 1e-15:
            hit = _line_crossing(segment.start, segment.end, value, axis)
            if hit is not None:
                position, travel = hit
                found.append(StationCrossing(axis, value, position, travel, index))
        else:
            found.extend(_arc_crossings(segment, value, axis, index))
    return tuple(sorted(found, key=lambda item: (item.position, item.segment_index)))


def _extents(segments: tuple[ResolvedSegment, ...]) -> list[tuple[float, float]]:
    points: list[tuple[float, float]] = []
    for segment in segments:
        points.extend((segment.start, segment.end))
        if abs(segment.bulge) <= 1e-15:
            continue
        center, radius, start_angle, sweep = arc_geometry(segment.start, segment.end, segment.bulge)
        for mark in _ANGLE_MARKS:
            if _sweep_parameter(mark, start_angle, sweep) is None:
                continue
            points.append((center[0] + radius * math.cos(mark), center[1] + radius * math.sin(mark)))
    return points


def profile_measures(perimeter: ResolvedPerimeter) -> dict[str, float]:
    points = _extents(perimeter.segments)
    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    area = 0.0
    for segment in perimeter.segments:
        area += segment.start[0] * segment.end[1] - segment.end[0] * segment.start[1]
        if abs(segment.bulge) <= 1e-15:
            continue
        _center, radius, _start, sweep = arc_geometry(segment.start, segment.end, segment.bulge)
        area += radius * radius * (sweep - math.sin(sweep))
    closure = math.hypot(
        perimeter.segments[0].start[0] - perimeter.segments[-1].end[0],
        perimeter.segments[0].start[1] - perimeter.segments[-1].end[1],
    )
    return {
        "width": max(xs) - min(xs),
        "length": max(ys) - min(ys),
        "signed_area": 0.5 * area,
        "closure": closure,
    }


def _segments_from(vertices: tuple[ArcVertex, ...], mapping: DirectedTransform) -> tuple[ResolvedSegment, ...]:
    if len(vertices) < 3:
        raise DatumContractError("open_profile", "fewer than three vertices")
    segments = []
    for index, vertex in enumerate(vertices):
        nxt = vertices[(index + 1) % len(vertices)]
        start = apply_point(mapping, (vertex.x, vertex.y))
        end = apply_point(mapping, (nxt.x, nxt.y))
        bulge = transformed_bulge(vertex.bulge, mapping)
        if math.hypot(end[0] - start[0], end[1] - start[1]) <= 1e-9:
            raise DatumContractError("open_profile", "zero-length segment")
        segments.append(ResolvedSegment(start, end, bulge))
    return tuple(segments)


def resolve_j45(
    perimeter: J45PerimeterSource,
    soundhole: J45SoundholeSource,
    hops: tuple[DirectedTransform, ...],
) -> ResolvedJ45:
    _require_records(perimeter, soundhole, hops)
    _require_authority(perimeter, soundhole)
    mapping = compose(hops, "j45-resolved")
    _require_mapping(perimeter, mapping)
    segments = _segments_from(perimeter.vertices, mapping)
    measures = profile_measures(ResolvedPerimeter(
        provenance=Provenance("pending", perimeter.revision, perimeter.locator, perimeter.role, perimeter.evidence_class, (), "profile"),
        frame=mapping.destination,
        segments=segments,
    ))
    if measures["closure"] > 1e-6:
        raise DatumContractError("open_profile", "segments do not close")
    if measures["signed_area"] <= 0.0:
        raise DatumContractError("mirrored_fixture", "winding is clockwise")
    transform_ids = tuple(hop.transform_id for hop in hops)
    destination = mapping.destination
    return ResolvedJ45(
        perimeter=ResolvedPerimeter(
            provenance=Provenance(
                "j45-perimeter", perimeter.revision, perimeter.locator, perimeter.role,
                perimeter.evidence_class, transform_ids, "scoped-output",
            ),
            frame=destination,
            segments=segments,
        ),
        soundhole=ResolvedSoundhole(
            provenance=Provenance(
                "j45-soundhole", soundhole.revision, soundhole.locator, soundhole.role,
                soundhole.evidence_class, transform_ids, "scoped-output",
            ),
            frame=destination,
            center=apply_point(mapping, (soundhole.center_x or 0.0, soundhole.center_y or 0.0)),
            diameter=apply_length(mapping, soundhole.diameter or 0.0),
        ),
        evidence_class=perimeter.evidence_class,
        revision=perimeter.revision,
        variant=J45_VARIANT,
    )


def _sample_segment(segment: ResolvedSegment, chord_error: float) -> list[tuple[float, float]]:
    if abs(segment.bulge) <= 1e-15:
        return [segment.start]
    center, radius, start_angle, sweep = arc_geometry(segment.start, segment.end, segment.bulge)
    sagitta = radius * (1.0 - math.cos(abs(sweep) / 2.0))
    if sagitta <= chord_error:
        return [segment.start]
    ratio = min(1.0, max(-1.0, 1.0 - chord_error / radius))
    step = 2.0 * math.acos(ratio)
    count = max(1, math.ceil(abs(sweep) / step))
    direction = 1.0 if sweep > 0.0 else -1.0
    return [
        (
            center[0] + radius * math.cos(start_angle + direction * abs(sweep) * index / count),
            center[1] + radius * math.sin(start_angle + direction * abs(sweep) * index / count),
        )
        for index in range(count)
    ]


def sample_perimeter(perimeter: ResolvedPerimeter, chord_error: float) -> tuple[tuple[float, float], ...]:
    if not math.isfinite(chord_error) or chord_error <= 0.0:
        raise DatumContractError("nonfinite", "chord error")
    points: list[tuple[float, float]] = []
    for segment in perimeter.segments:
        points.extend(_sample_segment(segment, chord_error))
    return tuple(points)


def offset_line_point(
    start: tuple[float, float],
    end: tuple[float, float],
    point: tuple[float, float],
    distance: float,
    side: str,
) -> tuple[float, float]:
    """Move a point off a CCW finished edge. Outside is to the right of travel."""
    if distance <= 0.0 or not math.isfinite(distance):
        raise DatumContractError("bad_diameter", "offset distance")
    length = math.hypot(end[0] - start[0], end[1] - start[1])
    if length <= 1e-12:
        raise DatumContractError("open_profile", "offset line")
    right = ((end[1] - start[1]) / length, (start[0] - end[0]) / length)
    if side == "outside":
        normal = right
    elif side == "inside":
        normal = (-right[0], -right[1])
    else:
        raise DatumContractError("bad_frame", side)
    return (point[0] + normal[0] * distance, point[1] + normal[1] * distance)


def offset_circle(
    center: tuple[float, float], diameter: float, distance: float, side: str,
) -> tuple[tuple[float, float], float]:
    """Keep the center. Outside grows the diameter and inside shrinks it."""
    if distance <= 0.0 or diameter <= 0.0:
        raise DatumContractError("bad_diameter", "circle offset")
    if side == "outside":
        updated = diameter + 2.0 * distance
    elif side == "inside":
        updated = diameter - 2.0 * distance
    else:
        raise DatumContractError("bad_frame", side)
    if updated <= 0.0:
        raise DatumContractError("bad_diameter", "circle offset collapses")
    return center, updated


def scoped_outline_payload(resolved: ResolvedJ45, style_value: str, scale: float) -> ScopedOutlinePayload:
    if style_value != J45_VARIANT:
        raise DatumContractError("bad_variant", style_value)
    if scale != 1.0:
        raise DatumContractError("extra_scale", "generator scale is not applied to scoped J-45 geometry")
    points = tuple(segment.start for segment in resolved.perimeter.segments)
    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    return ScopedOutlinePayload(
        points=points,
        soundhole_center=resolved.soundhole.center,
        soundhole_diameter_mm=resolved.soundhole.diameter,
        width_mm=max(xs) - min(xs),
        length_mm=max(ys) - min(ys),
        centroid=(sum(xs) / len(xs), sum(ys) / len(ys)),
        bounding_box={"min_x": min(xs), "max_x": max(xs), "min_y": min(ys), "max_y": max(ys)},
        notes=(
            f"Scoped J-45 {resolved.evidence_class.value} revision {resolved.revision}. Not manufacturing output.",
            "Finished edge only. Cutter compensation is not applied.",
            "Soundhole center is the resolved datum, not the bounding-box estimate.",
        ),
    )
