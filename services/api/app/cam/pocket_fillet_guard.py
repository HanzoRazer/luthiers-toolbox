"""Corner fillets only where the wood they skip is cut by another pass (POCKET-R4).

A fillet rounds a sharp corner of the tool path. The tool then no longer
reaches the wood the sharp corner would have cut: part of the disc of tool
radius around the corner. On a wall or island ring nothing else cuts that
wood, so the pocket corner is left uncut (0.71 mm2 per 90 degree corner for a
0.5 mm fillet with a 6 mm tool). Whether a corner was filleted also depended
on point spacing, because ``_fillet`` refuses legs shorter than t / 0.45.

``FilletGuard.allows`` keeps a fillet only if the wood swept by the sharp
corner (its two legs, swept by the tool radius) is still swept by the
filleted corner or by other cutting segments of the path. Segments next to
any sharp vertex are not counted as "other", so no fillet relies on a
neighbouring corner that may itself be filleted.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

from shapely.geometry import LineString
from shapely.ops import unary_union
from shapely.strtree import STRtree

from .pocket_links import split_runs

Point = Tuple[float, float]

#: Uncut wood a fillet may leave behind (mm2): polygon-buffer noise only.
SKIP_TOL_MM2 = 1e-3
#: Interior angle below which a vertex is a corner (matches inject_min_fillet).
SHARP_DEG = 160.0
_QUAD_SEGS = 32


def _interior_angle(p0: Point, p1: Point, p2: Point) -> float:
    a = math.atan2(p0[1] - p1[1], p0[0] - p1[0]) - math.atan2(p2[1] - p1[1], p2[0] - p1[0])
    return abs(math.remainder(a, 2 * math.pi))


def arc_points(arc: Dict[str, Any], n: int = 16) -> List[Point]:
    """Points along a fillet arc dict (as built by ``_fillet``), the short way round."""
    a0, a1 = math.radians(arc["start"]), math.radians(arc["end"])
    d = math.remainder(a1 - a0, 2 * math.pi)
    return [(arc["cx"] + arc["r"] * math.cos(a0 + d * i / n),
             arc["cy"] + arc["r"] * math.sin(a0 + d * i / n)) for i in range(n + 1)]


class FilletGuard:
    """Decides whether a corner fillet leaves wood that no other pass cuts."""

    def __init__(self, path: Sequence[Optional[Point]], tool_radius: float):
        self.r = tool_radius
        sharp = set()
        segments: List[Tuple[Point, Point]] = []
        for run in split_runs(path):
            for i in range(1, len(run) - 1):
                if _interior_angle(run[i - 1], run[i], run[i + 1]) < math.radians(SHARP_DEG):
                    sharp.add(tuple(run[i]))
            segments.extend((tuple(a), tuple(b)) for a, b in zip(run, run[1:]) if a != b)
        others = [LineString(s) for s in segments if s[0] not in sharp and s[1] not in sharp]
        self._others = others
        self._tree = STRtree(others) if others else None

    def allows(self, p0: Point, p1: Point, p2: Point, arc: Dict[str, Any], t1: Point, t2: Point) -> bool:
        sharp = LineString([p0, p1, p2]).buffer(self.r, quad_segs=_QUAD_SEGS)
        cover = [LineString([p0, t1, *arc_points(arc), t2, p2]).buffer(self.r, quad_segs=_QUAD_SEGS)]
        if self._tree is not None:
            near = self._tree.query(sharp)
            cover.extend(self._others[i].buffer(self.r, quad_segs=_QUAD_SEGS) for i in near)
        return sharp.difference(unary_union(cover)).area <= SKIP_TOL_MM2
