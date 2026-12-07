"""Shape checks for a resolved J-45 perimeter and its soundhole.

Two checks that net signed area cannot make:

* the perimeter is simple: no two segments cross or touch, except adjacent
  segments at the vertex they share;
* the soundhole circle lies inside the perimeter and clears every segment.

Both run on resolved destination-frame geometry, lines and true arcs, never on
a sampled polyline. Kept out of ``j45_datum`` so that file stays under its size
ceiling.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from ..datum import DatumContractError

if TYPE_CHECKING:
    from .j45_datum import ResolvedSegment

Point = tuple[float, float]
# Points closer than this (mm) are the same point. Contact closer than this to a
# segment counts as touching it.
CONTACT_TOLERANCE_MM = 1e-6
_PARAM_EPS = 1e-9


def _is_line(segment: "ResolvedSegment") -> bool:
    return abs(segment.bulge) <= 1e-15


def _arc(segment: "ResolvedSegment") -> tuple[Point, float, float, float]:
    from .j45_datum import arc_geometry

    return arc_geometry(segment.start, segment.end, segment.bulge)


def _on_sweep(point: Point, center: Point, start_angle: float, sweep: float) -> bool:
    """True when ``point`` (already on the circle) lies within the arc's sweep, endpoints included."""
    angle = math.atan2(point[1] - center[1], point[0] - center[0])
    delta = math.atan2(math.sin(angle - start_angle), math.cos(angle - start_angle))
    if sweep > 0.0 and delta < -_PARAM_EPS:
        delta += 2.0 * math.pi
    if sweep < 0.0 and delta > _PARAM_EPS:
        delta -= 2.0 * math.pi
    return -_PARAM_EPS <= delta / sweep <= 1.0 + _PARAM_EPS


def _line_line(a: "ResolvedSegment", b: "ResolvedSegment") -> list[Point]:
    (x1, y1), (x2, y2) = a.start, a.end
    (x3, y3), (x4, y4) = b.start, b.end
    rx, ry = x2 - x1, y2 - y1
    sx, sy = x4 - x3, y4 - y3
    denom = rx * sy - ry * sx
    qx, qy = x3 - x1, y3 - y1
    if abs(denom) <= 1e-12 * math.hypot(rx, ry) * math.hypot(sx, sy):
        # Parallel. Collinear overlap is contact along a run; report its ends.
        if abs(qx * ry - qy * rx) > CONTACT_TOLERANCE_MM * math.hypot(rx, ry):
            return []
        length_sq = rx * rx + ry * ry
        t0 = (qx * rx + qy * ry) / length_sq
        t1 = ((x4 - x1) * rx + (y4 - y1) * ry) / length_sq
        low, high = max(0.0, min(t0, t1)), min(1.0, max(t0, t1))
        if low > high + _PARAM_EPS:
            return []
        return [(x1 + low * rx, y1 + low * ry), (x1 + high * rx, y1 + high * ry)]
    t = (qx * sy - qy * sx) / denom
    u = (qx * ry - qy * rx) / denom
    if -_PARAM_EPS <= t <= 1.0 + _PARAM_EPS and -_PARAM_EPS <= u <= 1.0 + _PARAM_EPS:
        return [(x1 + t * rx, y1 + t * ry)]
    return []


def _line_arc(line: "ResolvedSegment", arc: "ResolvedSegment") -> list[Point]:
    center, radius, start_angle, sweep = _arc(arc)
    (x1, y1), (x2, y2) = line.start, line.end
    dx, dy = x2 - x1, y2 - y1
    fx, fy = x1 - center[0], y1 - center[1]
    a = dx * dx + dy * dy
    b = 2.0 * (fx * dx + fy * dy)
    c = fx * fx + fy * fy - radius * radius
    disc = b * b - 4.0 * a * c
    if disc < 0.0:
        return []
    root = math.sqrt(disc)
    found = []
    for t in {(-b - root) / (2.0 * a), (-b + root) / (2.0 * a)}:
        if -_PARAM_EPS <= t <= 1.0 + _PARAM_EPS:
            point = (x1 + t * dx, y1 + t * dy)
            if _on_sweep(point, center, start_angle, sweep):
                found.append(point)
    return found


def _arc_arc(a: "ResolvedSegment", b: "ResolvedSegment") -> list[Point]:
    c1, r1, s1, w1 = _arc(a)
    c2, r2, s2, w2 = _arc(b)
    dx, dy = c2[0] - c1[0], c2[1] - c1[1]
    distance = math.hypot(dx, dy)
    if distance <= CONTACT_TOLERANCE_MM and abs(r1 - r2) <= CONTACT_TOLERANCE_MM:
        # Same circle: the arcs meet wherever an endpoint of one lies on the other's sweep.
        return [p for p in (b.start, b.end) if _on_sweep(p, c1, s1, w1)] + [
            p for p in (a.start, a.end) if _on_sweep(p, c2, s2, w2)
        ]
    if distance <= CONTACT_TOLERANCE_MM or distance > r1 + r2 or distance < abs(r1 - r2):
        return []
    along = (r1 * r1 - r2 * r2 + distance * distance) / (2.0 * distance)
    height = math.sqrt(max(0.0, r1 * r1 - along * along))
    mx, my = c1[0] + along * dx / distance, c1[1] + along * dy / distance
    candidates = {
        (mx + height * -dy / distance, my + height * dx / distance),
        (mx - height * -dy / distance, my - height * dx / distance),
    }
    return [p for p in candidates if _on_sweep(p, c1, s1, w1) and _on_sweep(p, c2, s2, w2)]


def _contacts(a: "ResolvedSegment", b: "ResolvedSegment") -> list[Point]:
    if _is_line(a) and _is_line(b):
        return _line_line(a, b)
    if _is_line(a):
        return _line_arc(a, b)
    if _is_line(b):
        return _line_arc(b, a)
    return _arc_arc(a, b)


def _same(p: Point, q: Point) -> bool:
    return math.hypot(p[0] - q[0], p[1] - q[1]) <= CONTACT_TOLERANCE_MM


def require_simple_perimeter(segments: tuple["ResolvedSegment", ...]) -> None:
    """Raise ``self_intersection`` if any two segments cross or touch.

    Adjacent segments may meet only at the vertex they share. A contact anywhere
    else, including a second contact between neighbours, is a crossing.
    """
    count = len(segments)
    for i in range(count):
        for j in range(i + 1, count):
            shared: Point | None = None
            if j == i + 1:
                shared = segments[i].end
            elif i == 0 and j == count - 1:
                shared = segments[j].end
            for point in _contacts(segments[i], segments[j]):
                if shared is not None and _same(point, shared):
                    continue
                raise DatumContractError(
                    "self_intersection",
                    f"segments {i} and {j} meet at ({point[0]:.3f}, {point[1]:.3f})",
                )


def _distance_to_segment(point: Point, segment: "ResolvedSegment") -> float:
    if _is_line(segment):
        (x1, y1), (x2, y2) = segment.start, segment.end
        dx, dy = x2 - x1, y2 - y1
        t = ((point[0] - x1) * dx + (point[1] - y1) * dy) / (dx * dx + dy * dy)
        t = min(1.0, max(0.0, t))
        return math.hypot(point[0] - (x1 + t * dx), point[1] - (y1 + t * dy))
    center, radius, start_angle, sweep = _arc(segment)
    to_center = math.hypot(point[0] - center[0], point[1] - center[1])
    if to_center > 0.0:
        nearest = (
            center[0] + radius * (point[0] - center[0]) / to_center,
            center[1] + radius * (point[1] - center[1]) / to_center,
        )
        if _on_sweep(nearest, center, start_angle, sweep):
            return abs(to_center - radius)
    return min(
        math.hypot(point[0] - segment.start[0], point[1] - segment.start[1]),
        math.hypot(point[0] - segment.end[0], point[1] - segment.end[1]),
    )


def _monotone_pieces(segment: "ResolvedSegment") -> list[tuple[Point, Point, float | None]]:
    """Split a segment into pieces monotone in Y: (start, end, branch sign).

    The branch sign is None for a line, else +1 / -1 for the circle half
    (x right / left of center) the piece lies on. Piece ends that are segment
    vertices reuse the vertex coordinates exactly, so neighbouring segments see
    the same Y at a shared vertex.
    """
    if _is_line(segment):
        return [(segment.start, segment.end, None)]
    center, radius, start_angle, sweep = _arc(segment)
    cuts = []
    for mark in (math.pi / 2.0, -math.pi / 2.0):  # top and bottom of the circle
        delta = math.atan2(math.sin(mark - start_angle), math.cos(mark - start_angle))
        if sweep > 0.0 and delta < 0.0:
            delta += 2.0 * math.pi
        if sweep < 0.0 and delta > 0.0:
            delta -= 2.0 * math.pi
        fraction = delta / sweep
        if _PARAM_EPS < fraction < 1.0 - _PARAM_EPS:
            cuts.append((fraction, (center[0], center[1] + radius * math.sin(mark))))
    cuts.sort()
    fractions = [0.0] + [f for f, _ in cuts] + [1.0]
    points = [segment.start] + [p for _, p in cuts] + [segment.end]
    pieces = []
    for index in range(len(points) - 1):
        middle = start_angle + sweep * (fractions[index] + fractions[index + 1]) / 2.0
        pieces.append((points[index], points[index + 1], 1.0 if math.cos(middle) >= 0.0 else -1.0))
    return pieces


def _winding_number(point: Point, segments: tuple["ResolvedSegment", ...]) -> int:
    """Winding number of the boundary about ``point``, by a ray toward +X.

    Half-open rule: a Y-monotone piece counts only when exactly one of its ends
    is strictly above the ray. A piece lying along the ray never counts, and a
    vertex on the ray is counted once, by the piece leaving or entering above it.
    """
    px, py = point
    winding = 0
    for segment in segments:
        center, radius = (None, 0.0) if _is_line(segment) else _arc(segment)[:2]
        for start, end, branch in _monotone_pieces(segment):
            if (start[1] > py) == (end[1] > py):
                continue
            if branch is None:
                x = start[0] + (py - start[1]) * (end[0] - start[0]) / (end[1] - start[1])
            else:
                assert center is not None
                x = center[0] + branch * math.sqrt(max(0.0, radius * radius - (py - center[1]) ** 2))
            if x > px:
                winding += 1 if end[1] > start[1] else -1
    return winding


def require_contained_soundhole(
    segments: tuple["ResolvedSegment", ...], center: Point, diameter: float,
) -> None:
    """Raise ``soundhole_outside`` unless the whole circle lies inside the perimeter.

    The center must be inside (nonzero winding, see ``_winding_number``), and its distance to every
    segment must exceed the radius, so the circle neither crosses nor touches
    the edge.
    """
    radius = diameter / 2.0
    if _winding_number(center, segments) == 0:
        raise DatumContractError("soundhole_outside", f"center ({center[0]:.3f}, {center[1]:.3f}) is outside the body")
    for index, segment in enumerate(segments):
        clearance = _distance_to_segment(center, segment) - radius
        if clearance <= CONTACT_TOLERANCE_MM:
            raise DatumContractError(
                "soundhole_outside", f"soundhole reaches segment {index} (clearance {clearance:.3f} mm)",
            )
