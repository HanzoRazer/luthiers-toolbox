"""One J-45 mould half from the v5 cavity reference.

The cavity edge is the finished perimeter, neck-end centre to tail-end centre.
A 60 mm band sits outside that edge. Each ear runs 50 mm out from the joint
and 110 mm past the body end. Registration holes sit on the band centreline.
Tabs are not placed here. Nothing in this module admits evidence.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Sequence

from shapely.geometry import LineString, Point as ShapelyPoint, Polygon

from ..datum import DatumContractError
from .j45_datum import ResolvedSegment, _sample_segment
from .j45_v5 import mold_cavity_reference

if TYPE_CHECKING:
    from .j45_v5 import ResolvedJ45

BAND_MM = 60.0
EAR_OUT_MM = 50.0
EAR_PAST_MM = 110.0
HOLE_DIAMETER_MM = 6.35
REGISTRATION_HOLES = 12
# Eleven gaps, plus a 0.75-spacing margin at each end of the band centreline.
HOLE_MARGIN_FACTOR = 0.75
HOLE_DIVISOR = 12.5
JOINT_PIN_INSET_MM = 30.0
OUTER_TABS = 4
TAB_WIDTH_MM = 8.0
TAB_HEIGHT_MM = 3.0
CHORD_ERROR_MM = 0.002
# A tool centre closer than this to the plan line is on the cavity edge.
CAVITY_KEEP_OUT_MM = BAND_MM / 2.0
SIDES = ("bass", "treble")

Point = tuple[float, float]


@dataclass(frozen=True)
class MouldHalf:
    """The closed part outline for one side, and the holes drilled in it."""

    side: str
    part: tuple[Point, ...]
    cavity: tuple[Point, ...]
    outer_edge: tuple[Point, ...]
    holes: tuple[Point, ...]
    body_end_y: float
    width_mm: float
    length_mm: float


def build_half(resolved: ResolvedJ45, side: str) -> MouldHalf:
    """The half whose cavity is ``mold_cavity_reference(resolved)``."""
    reference = mold_cavity_reference(resolved)
    chain = _cavity_chain(reference, _require_side(side))
    return _assemble(side, chain)


def fixed_tab_points(half: MouldHalf) -> tuple[Point, ...]:
    """Joint-face midpoints, then four centres along the outer edge.

    The outer centres are half-spacing on the ear sides and the band. The
    cavity edge is not in that edge, so these points stay off the plan line.
    """
    edge = LineString(half.outer_edge)
    spacing = edge.length / OUTER_TABS
    outers = tuple(_at(edge, (index + 0.5) * spacing) for index in range(OUTER_TABS))
    neck = (0.0, -EAR_PAST_MM / 2.0)
    tail = (0.0, half.body_end_y + EAR_PAST_MM / 2.0)
    return (neck, *outers, tail)


def lies_on_cavity(point: Point, cavity: tuple[Point, ...]) -> bool:
    """True when ``point`` is on the plan line, within the band's half-width."""
    return LineString(cavity).distance(ShapelyPoint(point)) < CAVITY_KEEP_OUT_MM


def span_meets_cavity(span: Sequence[Point], cavity: Sequence[Point]) -> bool:
    """True when any point of the span polyline is inside the keep-out.

    A distance of exactly ``CAVITY_KEEP_OUT_MM`` stays clear. The ends and the
    mid-length point are not a substitute for the polyline.
    """
    points = _dedupe([(float(point[0]), float(point[1])) for point in span])
    if len(points) < 2:
        return lies_on_cavity(points[0], tuple(cavity))
    return LineString(points).distance(LineString(tuple(cavity))) < CAVITY_KEEP_OUT_MM


def require_span_off_cavity(span: Sequence[Point], cavity: Sequence[Point]) -> None:
    """Refuse a span whose polyline comes inside the cavity keep-out."""
    if span_meets_cavity(span, cavity):
        raise DatumContractError(
            "cavity_tab",
            "a tab is on the cavity edge; the plan line stays clear",
        )


def tool_centre_ring(part: tuple[Point, ...], radius_mm: float) -> list[Point]:
    """Outside cutter-centre ring. Positive radius grows away from the part."""
    if not math.isfinite(radius_mm) or radius_mm <= 0.0:
        raise DatumContractError("bad_diameter", "tool radius")
    polygon = Polygon(part)
    if not polygon.is_valid:
        raise DatumContractError("open_profile", "mould half is not a simple outline")
    buffered = polygon.buffer(radius_mm, join_style=1, resolution=16)
    coords = list(buffered.exterior.coords)
    if len(coords) >= 2 and coords[0] == coords[-1]:
        coords = coords[:-1]
    if len(coords) < 3:
        raise DatumContractError("open_profile", "tool path did not close")
    return [(float(x), float(y)) for x, y in coords]


def start_at(path: list[Point], target: Point) -> list[Point]:
    """Rotate a closed ring so it starts on ``target``. Refuse a miss."""
    count = len(path)
    best: tuple[float, int, float] | None = None
    for index in range(count):
        hit = _edge_hit(path[index], path[(index + 1) % count], target)
        if hit is not None and (best is None or hit[0] < best[0]):
            best = (hit[0], index, hit[1])
    if best is None or best[0] > CHORD_ERROR_MM:
        raise DatumContractError("neck_start", "mould path misses the joint-face start")
    _error, index, ratio = best
    if ratio <= 1e-6:
        return path[index:] + path[:index]
    nxt = (index + 1) % count
    if ratio >= 1.0 - 1e-6:
        return path[nxt:] + path[:nxt]
    # The closing edge is path[-1] -> path[0]. path[0:] is already the whole ring.
    if nxt == 0:
        return [target, *path]
    return [target, *path[nxt:], *path[: index + 1]]


def neck_joint_start(side: str, radius_mm: float) -> Point:
    """Tool centre beside the neck joint face. Bass is -X of the joint."""
    sign = -1.0 if _require_side(side) == "bass" else 1.0
    return (sign * radius_mm, -EAR_PAST_MM / 2.0)


def project_station(path: tuple[Point, ...] | list[Point], point: Point) -> tuple[float, Point]:
    """Station and closest point of ``point`` on a closed ring."""
    ring = list(path) + [path[0]]
    line = LineString(ring)
    station = float(line.project(ShapelyPoint(point)))
    found = line.interpolate(station)
    return station, (float(found.x), float(found.y))


def _assemble(side: str, chain: list[Point]) -> MouldHalf:
    body_end = chain[-1][1]
    sign = 1.0 if side == "bass" else -1.0
    x_ear = sign * EAR_OUT_MM
    curve = _offset_curve(chain, BAND_MM, _outward(side))
    outer_curve = _between_crossings(list(curve.coords), x_ear)
    y_neck = -EAR_PAST_MM
    y_tail = body_end + EAR_PAST_MM
    outer = _dedupe([(x_ear, y_neck), *outer_curve, (x_ear, y_tail)])
    part = _dedupe([*chain, (0.0, y_tail), (x_ear, y_tail), *reversed(outer_curve), (x_ear, y_neck), (0.0, y_neck)])
    holes = _registration(chain, side) + _pins(body_end)
    width, length = _extents(part)
    return MouldHalf(side, tuple(part), tuple(chain), tuple(outer), holes, body_end, width, length)


def _cavity_chain(reference: dict, side: str) -> list[Point]:
    verts = reference["vertices_mm"]
    origin, tail = _joint_indices(verts)
    segments = _segments(verts)
    bass = _walk(segments, origin, tail)
    chosen = bass if side == "bass" else _reverse_chain(_walk(segments, tail, origin))
    if not chosen:
        raise DatumContractError("open_profile", "cavity half is empty")
    return _sample(chosen)


def _registration(chain: list[Point], side: str) -> tuple[Point, ...]:
    curve = _offset_curve(chain, BAND_MM / 2.0, _outward(side))
    spacing = curve.length / HOLE_DIVISOR
    return tuple(_at(curve, (index + HOLE_MARGIN_FACTOR) * spacing) for index in range(REGISTRATION_HOLES))


def _pins(body_end: float) -> tuple[Point, ...]:
    return ((0.0, -JOINT_PIN_INSET_MM), (0.0, body_end + JOINT_PIN_INSET_MM))


def _offset_curve(points: list[Point], distance: float, which: str) -> LineString:
    offset = LineString(points).parallel_offset(distance, which, join_style=1, resolution=16)
    if offset.geom_type != "LineString" or offset.is_empty:
        raise DatumContractError("open_profile", "band offset did not return one curve")
    return offset


def _between_crossings(coords: list, x_edge: float) -> list[Point]:
    hits = [_crossing(coords, index, x_edge) for index in range(len(coords) - 1)]
    found = [hit for hit in hits if hit is not None]
    if len(found) < 2:
        raise DatumContractError("open_profile", "band does not meet both ears")
    found.sort(key=lambda item: item[1][1])
    neck_i, neck_pt = found[0]
    tail_i, tail_pt = found[-1]
    mid = [(float(x), float(y)) for x, y in coords[neck_i + 1:tail_i + 1]]
    return [neck_pt, *mid, tail_pt]


def _crossing(coords: list, index: int, x_edge: float) -> tuple[int, Point] | None:
    ax, ay = coords[index][0], coords[index][1]
    bx, by = coords[index + 1][0], coords[index + 1][1]
    span = bx - ax
    if abs(span) <= 1e-12 or (ax - x_edge) * (bx - x_edge) > 0.0:
        return None
    ratio = (x_edge - ax) / span
    if ratio < 0.0 or ratio > 1.0:
        return None
    return index, (x_edge, ay + ratio * (by - ay))


def _joint_indices(verts: list[dict]) -> tuple[int, int]:
    origin = None
    tail = None
    for index, vert in enumerate(verts):
        if abs(float(vert["x_mm"])) > 1e-4:
            continue
        if abs(float(vert["y_mm"])) < 1e-4:
            origin = index
        elif tail is None or float(vert["y_mm"]) > float(verts[tail]["y_mm"]):
            tail = index
    if origin is None or tail is None:
        raise DatumContractError("open_profile", "cavity has no joint ends")
    return origin, tail


def _segments(verts: list[dict]) -> list[ResolvedSegment]:
    count = len(verts)
    return [
        ResolvedSegment(
            (float(vert["x_mm"]), float(vert["y_mm"])),
            (float(verts[(index + 1) % count]["x_mm"]), float(verts[(index + 1) % count]["y_mm"])),
            float(vert["bulge"]),
        )
        for index, vert in enumerate(verts)
    ]


def _walk(segments: list[ResolvedSegment], start: int, end: int) -> list[ResolvedSegment]:
    chosen: list[ResolvedSegment] = []
    index = start
    while index != end:
        chosen.append(segments[index])
        index = (index + 1) % len(segments)
        if len(chosen) > len(segments):
            raise DatumContractError("open_profile", "cavity half did not close")
    return chosen


def _reverse_chain(segments: list[ResolvedSegment]) -> list[ResolvedSegment]:
    return [ResolvedSegment(segment.end, segment.start, -segment.bulge) for segment in reversed(segments)]


def _sample(segments: list[ResolvedSegment]) -> list[Point]:
    points: list[Point] = []
    for segment in segments:
        points.extend(_sample_segment(segment, CHORD_ERROR_MM))
    points.append(segments[-1].end)
    return points


def _extents(part: list[Point]) -> tuple[float, float]:
    xs = [point[0] for point in part]
    ys = [point[1] for point in part]
    return max(xs) - min(xs), max(ys) - min(ys)


def _at(curve: LineString, distance: float) -> Point:
    point = curve.interpolate(distance)
    return (float(point.x), float(point.y))


def _dedupe(points: list[Point]) -> list[Point]:
    chosen: list[Point] = []
    for point in points:
        if not chosen or math.hypot(point[0] - chosen[-1][0], point[1] - chosen[-1][1]) > 1e-6:
            chosen.append((float(point[0]), float(point[1])))
    return chosen


def _outward(side: str) -> str:
    return "right" if side == "bass" else "left"


def _require_side(side: str) -> str:
    if side not in SIDES:
        raise DatumContractError("bad_variant", "half must be bass or treble")
    return side


def _edge_hit(start: Point, end: Point, target: Point) -> tuple[float, float] | None:
    dx, dy = end[0] - start[0], end[1] - start[1]
    length_sq = dx * dx + dy * dy
    if length_sq <= 0.0:
        return None
    ratio = ((target[0] - start[0]) * dx + (target[1] - start[1]) * dy) / length_sq
    ratio = min(1.0, max(0.0, ratio))
    error = math.hypot(start[0] + ratio * dx - target[0], start[1] + ratio * dy - target[1])
    return error, ratio
