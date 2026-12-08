"""Reusable cut measurement for pocket toolpaths (POCKET-R1).

Measures what the tool actually cuts, from the move list a planner returns:

* every move whose start and end are both below Z0 is a cut, swept by a disc of
  the tool's radius (a plunge at one XY point sweeps a disc);
* the allowed area is the pocket boundary minus its islands;
* ``percent_cleared`` is the share of the allowed area the tool sweeps;
* ``outside_mm2`` is the swept area that falls outside the allowed area, i.e.
  into a wall or an island;
* ``percent_reachable_cleared`` (when ``margin`` is given) is the share of the
  reachable area the tool sweeps: the pocket inset by tool radius + margin,
  then expanded by tool radius (POCKET-R3b; the stack's 99.9% acceptance).

Rapids are included if they run below Z0: a G0 at cutting depth still cuts.
Arc moves are measured by their chord, so callers should pass tessellated
paths (``plan()`` already tessellates its fillet arcs).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Iterable, Iterator, List, Optional, Sequence, Tuple

Point = Tuple[float, float]

#: Buffer resolution: 32 segments per quarter circle keeps the polygonal disc
#: within 0.0036 mm of a 3 mm radius, far below any tolerance used here.
_QUAD_SEGS = 32


@dataclass(frozen=True)
class CutReport:
    percent_cleared: float
    outside_mm2: float
    allowed_mm2: float
    swept_mm2: float
    cut_segments: int
    #: Share of the area the tool can reach (see ``reachable_region``); None if
    #: no margin was given.
    percent_reachable_cleared: Optional[float] = None

    def summary(self) -> str:
        reach = ("" if self.percent_reachable_cleared is None
                 else f", reachable {self.percent_reachable_cleared:.3f}%")
        return (
            f"cleared {self.percent_cleared:.2f}% of {self.allowed_mm2:.1f} mm2{reach}, "
            f"outside {self.outside_mm2:.3f} mm2, {self.cut_segments} cut segments"
        )


def cutting_segments(moves: Iterable[Dict[str, Any]]) -> Iterator[Tuple[Point, Point]]:
    """Yield the XY segments travelled with the tool below Z0."""
    pos: Dict[str, float] = {}
    for m in moves:
        nxt = dict(pos)
        nxt.update({k: float(m[k]) for k in ("x", "y", "z") if m.get(k) is not None})
        below = pos.get("z", 1.0) < 0 and nxt.get("z", 1.0) < 0
        if below and "x" in pos and "y" in pos and "x" in nxt and "y" in nxt:
            yield (pos["x"], pos["y"]), (nxt["x"], nxt["y"])
        pos = nxt


def allowed_region(boundary: Sequence[Point], islands: Sequence[Sequence[Point]] = ()):
    from shapely.geometry import Polygon

    region = Polygon(boundary)
    for island in islands:
        region = region.difference(Polygon(island))
    return region


def reachable_region(boundary: Sequence[Point], islands: Sequence[Sequence[Point]], tool_d: float, margin: float):
    """The area a tool of ``tool_d`` can reach while keeping ``margin`` from every wall.

    The original pocket (boundary minus islands) inset by tool radius + margin,
    then expanded by tool radius. Built from the pocket itself, not from the
    planner's rings, so a planner cannot define its own target.
    """
    r = tool_d / 2.0
    allowed = allowed_region(boundary, islands)
    return allowed.buffer(-(r + margin), quad_segs=_QUAD_SEGS).buffer(r, quad_segs=_QUAD_SEGS)


def swept_region(moves: Iterable[Dict[str, Any]], tool_d: float):
    from shapely.geometry import LineString, Point as SPoint
    from shapely.ops import unary_union

    r = tool_d / 2.0
    pieces: List[Any] = []
    for a, b in cutting_segments(moves):
        geom = LineString([a, b]) if a != b else SPoint(a)
        pieces.append(geom.buffer(r, quad_segs=_QUAD_SEGS))
    return unary_union(pieces) if pieces else None, len(pieces)


def measure_cut(
    moves: Iterable[Dict[str, Any]],
    boundary: Sequence[Point],
    islands: Sequence[Sequence[Point]] = (),
    tool_d: float = 6.0,
    margin: Optional[float] = None,
) -> CutReport:
    allowed = allowed_region(boundary, islands)
    reach = None if margin is None else reachable_region(boundary, islands, tool_d, margin)
    swept, count = swept_region(list(moves), tool_d)
    if swept is None:
        return CutReport(0.0, 0.0, allowed.area, 0.0, 0, None if reach is None else 0.0)
    return CutReport(
        percent_cleared=100.0 * swept.intersection(allowed).area / allowed.area,
        outside_mm2=swept.difference(allowed).area,
        allowed_mm2=allowed.area,
        swept_mm2=swept.area,
        cut_segments=count,
        percent_reachable_cleared=(None if reach is None
                                   else 100.0 * swept.intersection(reach).area / reach.area),
    )


# Reference pockets (6 mm tool). Coordinates in mm.
RECT_100x60: List[Point] = [(0.0, 0.0), (100.0, 0.0), (100.0, 60.0), (0.0, 60.0)]
ISLAND_40_20_60_40: List[Point] = [(40.0, 20.0), (60.0, 20.0), (60.0, 40.0), (40.0, 40.0)]
U_SHAPE: List[Point] = [
    (0.0, 0.0), (100.0, 0.0), (100.0, 60.0), (70.0, 60.0),
    (70.0, 20.0), (30.0, 20.0), (30.0, 60.0), (0.0, 60.0),
]
