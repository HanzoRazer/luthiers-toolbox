"""Safe links between pocket offset rings (POCKET-R2b).

A pocket path is a list of XY points. ``BREAK`` (``None``) between two points
means: retract to safe Z, rapid to the next point, plunge. Everything else is
cut at depth.

The planners used to join each ring to the next with a straight cut. On an
island pocket that cut crosses the island; on a U-shape it crosses the notch.
A link is now cut only if it is *proven clear*: its exact distance to every
boundary and island edge is at least the ring clearance (tool radius + margin)
less ``LINK_TOL_MM``, and it starts inside the pocket and outside every island.
Otherwise the planner emits ``BREAK``.
"""
from __future__ import annotations

import math
from typing import Iterable, List, Optional, Sequence, Tuple

from .planner_input_error import PlannerInputError  # POCKET-R7e

Point = Tuple[float, float]
BREAK = None
#: Matches the acceptance tolerance for cutting beyond the pocket (0.05 mm).
LINK_TOL_MM = 0.05


def split_runs(path: Iterable[Optional[Point]]) -> List[List[Point]]:
    """Split a path at ``BREAK`` markers; empty runs are dropped."""
    runs: List[List[Point]] = [[]]
    for p in path:
        if p is BREAK:
            if runs[-1]:
                runs.append([])
        else:
            runs[-1].append(p)
    return [r for r in runs if r]


def join_runs(runs: Iterable[Sequence[Point]]) -> List[Optional[Point]]:
    out: List[Optional[Point]] = []
    for run in runs:
        if not run:
            continue
        if out:
            out.append(BREAK)
        out.extend(run)
    return out


def closed_from(ring: Sequence[Point], start: int) -> List[Point]:
    """The ring traversed from ``start`` all the way round, back to ``start`` (POCKET-R3).

    Rings are stored as closed polygons without a repeated first point; a path
    that stops at the last vertex leaves the closing edge uncut.
    """
    ordered = list(ring[start:]) + list(ring[:start])
    return ordered + [ordered[0]] if len(ordered) > 1 else ordered


def orient_for_cut(rings: Sequence[Sequence[Point]], *, climb: bool) -> List[List[Point]]:
    """Ring direction for the milling mode (POCKET-R7c).

    The offsetter returns outer rings counter-clockwise and rings around islands
    clockwise: climb milling with a clockwise (M3) spindle. Conventional milling
    reverses every ring.
    """
    return [list(r) if climb else list(reversed(r)) for r in rings]


def lanes_from_rings(rings: Sequence[Sequence[Point]], clear: Optional["LinkClearance"] = None) -> List[Optional[Point]]:
    """Lanes: each ring cut from its own start, all the way round (POCKET-R7c).

    Shared by the L.1 and L.2 planners. A link between rings is cut only if
    ``clear`` proves it clear; otherwise it is a BREAK (POCKET-R2b).
    """
    path: List[Optional[Point]] = []
    for ring in rings:
        if not ring:
            continue
        if clear is not None:
            clear.link(path, ring[0])
        path.extend(closed_from(ring, 0))
    return path


def has_breaks(path: Sequence[Optional[Point]]) -> bool:
    return any(p is BREAK for p in path)


def _pt_seg_dist(p: Point, a: Point, b: Point) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 <= 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L2))
    return math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy))


def _cross(o: Point, a: Point, b: Point) -> float:
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def _segments_intersect(a: Point, b: Point, c: Point, d: Point) -> bool:
    d1, d2 = _cross(c, d, a), _cross(c, d, b)
    d3, d4 = _cross(a, b, c), _cross(a, b, d)
    return (d1 > 0) != (d2 > 0) and (d3 > 0) != (d4 > 0)


def seg_seg_dist(a: Point, b: Point, c: Point, d: Point) -> float:
    if _segments_intersect(a, b, c, d):
        return 0.0
    return min(_pt_seg_dist(a, c, d), _pt_seg_dist(b, c, d), _pt_seg_dist(c, a, b), _pt_seg_dist(d, a, b))


def _inside(p: Point, poly: Sequence[Point]) -> bool:
    inside = False
    n = len(poly)
    for i in range(n):
        (x1, y1), (x2, y2) = poly[i], poly[(i + 1) % n]
        if (y1 > p[1]) != (y2 > p[1]) and p[0] < x1 + (p[1] - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    return inside


class LinkClearance:
    """Decides whether a straight cut between two points stays clear of the walls."""

    def __init__(self, boundary: Sequence[Point], islands: Sequence[Sequence[Point]], clearance: float):
        self.boundary = [tuple(p) for p in boundary]
        self.islands = [[tuple(p) for p in isl] for isl in islands]
        self.need = clearance - LINK_TOL_MM
        self.edges = []
        for poly in [self.boundary, *self.islands]:
            n = len(poly)
            self.edges.extend((poly[i], poly[(i + 1) % n]) for i in range(n) if poly[i] != poly[(i + 1) % n])

    def is_clear(self, a: Point, b: Point) -> bool:
        if not _inside(a, self.boundary) or any(_inside(a, isl) for isl in self.islands):
            return False
        return all(seg_seg_dist(a, b, c, d) >= self.need for c, d in self.edges)

    def link(self, path: List[Optional[Point]], start: Point) -> None:
        """Append ``BREAK`` to ``path`` unless the cut from its tail to ``start`` is clear."""
        tail = path[-1] if path else None
        if tail is not None and not self.is_clear(tail, start):
            path.append(BREAK)


def depth_passes(z_final: float, stepdown: float) -> List[float]:
    """Z of each pass, last exactly z_final. Raises PlannerInputError if it cannot cut (POCKET-R6a).

    ``ceil(abs(z_final) / stepdown - 1e-9)`` passes: plain ``ceil(2.1 / 0.7)`` is 4,
    and accumulating ``stepdown`` gives 2.0999999999999996 then a repeat at 2.1.
    """
    if z_final >= 0 or stepdown <= 0:
        raise PlannerInputError(f"need z_final < 0 and stepdown > 0, got {z_final}, {stepdown}")
    n = max(1, math.ceil(-z_final / stepdown - 1e-9))
    return [-min(k * stepdown, -z_final) for k in range(1, n)] + [z_final]
