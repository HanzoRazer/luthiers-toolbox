"""
Read the pockets a DXF draws (POCKET-R8c).

read_pockets(dxf_bytes, layer) returns one (boundary, islands) pair per
pocket, in millimetres:

- every closed curve on the layer is flattened to within 0.01 mm
  (ezdxf.path.make_path(e).flattening(0.01)), so CIRCLE, ELLIPSE, SPLINE and
  bulged (arc) polyline segments keep their shape;
- an open curve, or an entity that is not a curve and not an annotation,
  raises DxfPocketError naming its type and handle;
- coordinates are scaled by $INSUNITS; a file with no units is read as mm,
  with a warning;
- nesting decides the role: a loop inside an even number of loops is a
  pocket boundary, inside an odd number it is an island of its innermost
  container, so drawing order does not matter;
- loops that cross or touch (or cross themselves) raise.
- LINE entities are chained into closed loops (open item 101, Ross's
  ruling): ends that meet within CHAIN_TOL_MM (0.001 mm, after unit
  scaling) are one vertex. An end that meets no other end (a gap or a
  dangling end), or a vertex where three or more ends meet (a branch),
  raises DxfPocketError naming the LINE handles. Nothing is bridged.
  Each chain starts at its lowest-left vertex and runs counter-clockwise,
  so drawing order does not change the loop.

Output order is fixed by geometry (lowest-left first), not drawing order.
"""

from __future__ import annotations

import logging
import os
import tempfile
from typing import List, Optional, Tuple

import ezdxf
from ezdxf import path as ezpath
from shapely.geometry import Polygon

logger = logging.getLogger(__name__)

Point = Tuple[float, float]
Loop = List[Point]
PocketLoops = Tuple[Loop, List[Loop]]

FLATTEN_MM = 0.01

# $INSUNITS code -> millimetres per drawing unit. Other codes raise.
_MM_PER_UNIT = {1: 25.4, 2: 304.8, 4: 1.0, 5: 10.0, 6: 1000.0, 14: 100.0}
_UNIT_NAMES = {0: "unitless", 1: "inches", 2: "feet", 4: "millimetres", 5: "centimetres", 6: "metres", 14: "decimetres"}

# No instrument part is this big. A larger loop means the file's units are
# wrong (a new ezdxf document says $INSUNITS=6, metres, unless told otherwise;
# open item 98).
MAX_EXTENT_MM = 3000.0

# Two LINE ends closer than this (mm, after unit scaling) are one vertex (open item 101).
CHAIN_TOL_MM = 0.001

_CURVES = {"LINE", "ARC", "CIRCLE", "ELLIPSE", "SPLINE", "LWPOLYLINE", "POLYLINE"}
_ANNOTATIONS = {
    "TEXT", "MTEXT", "DIMENSION", "ARC_DIMENSION", "LARGE_RADIAL_DIMENSION",
    "LEADER", "MLEADER", "MULTILEADER", "ATTDEF", "POINT", "VIEWPORT",
}


class DxfPocketError(ValueError):
    """The DXF does not describe pockets that can be cut as drawn."""


def _read_doc(dxf_bytes: bytes):
    fd, tmp = tempfile.mkstemp(suffix=".dxf")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(dxf_bytes)
        return ezdxf.readfile(tmp)
    finally:
        os.unlink(tmp)


def _scale(doc, warnings: Optional[List[str]]) -> float:
    code = int(doc.header.get("$INSUNITS", 0) or 0)
    if code == 0:
        msg = "DXF has no drawing units ($INSUNITS); read as millimetres"
        logger.warning(msg)
        if warnings is not None:
            warnings.append(msg)
        return 1.0
    if code not in _MM_PER_UNIT:
        raise DxfPocketError(f"DXF drawing units $INSUNITS={code} are not supported (use mm, cm, m, in or ft)")
    return _MM_PER_UNIT[code]


def _loop(e, scale: float) -> Loop:
    tag = f"{e.dxftype()} (handle {e.dxf.handle})"
    try:
        p = ezpath.make_path(e)
        pts = [(v.x * scale, v.y * scale) for v in p.flattening(FLATTEN_MM)]
    except (TypeError, ValueError, AttributeError) as exc:
        raise DxfPocketError(f"{tag} could not be read as a curve: {exc}") from exc
    if len(pts) < 2 or not p.is_closed and (abs(pts[0][0] - pts[-1][0]) > 1e-9 or abs(pts[0][1] - pts[-1][1]) > 1e-9):
        raise DxfPocketError(f"{tag} is open; every pocket and island must be a closed curve")
    if len(set(pts)) < 3:
        raise DxfPocketError(f"{tag} has fewer than 3 distinct points")
    pts[-1] = pts[0]
    return pts


def _handles(hs: List[str]) -> str:
    hs = sorted(hs, key=lambda h: int(h, 16))
    return ", ".join(hs) if len(hs) <= 6 else f"{', '.join(hs[:6])}, ... ({len(hs)} LINEs)"


class _Vertices:
    """Snap LINE ends to vertices: ends within CHAIN_TOL_MM are one vertex."""

    def __init__(self) -> None:
        self.pts: List[Point] = []
        self.ends: List[List[Tuple[int, str]]] = []  # per vertex: (line index, handle)
        self._grid: dict = {}

    def add(self, p: Point, line: int, handle: str) -> int:
        cx, cy = int(p[0] // CHAIN_TOL_MM), int(p[1] // CHAIN_TOL_MM)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for v in self._grid.get((cx + dx, cy + dy), ()):
                    q = self.pts[v]
                    if (q[0] - p[0]) ** 2 + (q[1] - p[1]) ** 2 <= CHAIN_TOL_MM ** 2:
                        self.ends[v].append((line, handle))
                        return v
        self.pts.append(p)
        self.ends.append([(line, handle)])
        self._grid.setdefault((cx, cy), []).append(len(self.pts) - 1)
        return len(self.pts) - 1


def _fmt(p: Point) -> str:
    return f"({p[0]:.3f}, {p[1]:.3f})"


def _check_degrees(vx: _Vertices) -> None:
    loose = [v for v, e in enumerate(vx.ends) if len(e) == 1]
    for v in loose:
        handle, p = vx.ends[v][0][1], vx.pts[v]
        others = [(((vx.pts[w][0] - p[0]) ** 2 + (vx.pts[w][1] - p[1]) ** 2) ** 0.5, vx.ends[w][0][1]) for w in loose if w != v]
        near = f"; nearest open end is {min(others)[0]:.4f} mm away (LINE handle {min(others)[1]})" if others else ""
        raise DxfPocketError(
            f"LINE (handle {handle}) has an open end at {_fmt(p)}: no other LINE end within "
            f"{CHAIN_TOL_MM} mm (a gap or a dangling end){near}; every pocket and island must be a closed curve")
    for v, e in enumerate(vx.ends):
        if len(e) > 2:
            raise DxfPocketError(
                f"LINEs (handles {_handles([h for _, h in e])}) meet at {_fmt(vx.pts[v])}: a branch of "
                f"{len(e)} ends; every pocket and island must be a simple closed curve")


def _walk(start: int, vx: _Vertices, lines: List[Tuple[int, int, str]], used: List[bool]) -> Tuple[List[int], List[str]]:
    order, handles, v = [start], [], start
    while True:
        nxt = next((li for li, _ in vx.ends[v] if not used[li]), None)
        if nxt is None:
            return order, handles
        used[nxt] = True
        a, b, h = lines[nxt]
        v = b if a == v else a
        handles.append(h)
        order.append(v)


def _chain_lines(raw: List[Tuple[Point, Point, str]]) -> List[Tuple[str, Loop]]:
    """Closed loops from LINE entities (open item 101). Raises on gaps, dangling ends, branches."""
    vx = _Vertices()
    lines = []
    for i, (p, q, h) in enumerate(raw):
        a, b = vx.add(p, i, h), vx.add(q, i, h)
        if a == b:
            raise DxfPocketError(f"LINE (handle {h}) has zero length (ends within {CHAIN_TOL_MM} mm)")
        lines.append((a, b, h))
    _check_degrees(vx)
    used, out = [False] * len(lines), []
    for start in sorted(range(len(vx.pts)), key=lambda v: (vx.pts[v][1], vx.pts[v][0])):
        if all(used[li] for li, _ in vx.ends[start]):
            continue
        order, handles = _walk(start, vx, lines, used)
        pts = [vx.pts[v] for v in order]
        if sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(pts, pts[1:])) < 0:
            pts.reverse()  # counter-clockwise, whichever way the LINEs were drawn
        tag = f"LINE chain (handles {_handles(handles)})"
        if len(set(pts)) < 3:
            raise DxfPocketError(f"{tag} has fewer than 3 distinct points")
        out.append((tag, pts))
    return out


def _loops(doc, layer: Optional[str], scale: float) -> List[Tuple[str, Loop]]:
    out, raw_lines = [], []
    for e in doc.modelspace():
        if layer is not None and e.dxf.layer != layer:
            continue
        kind = e.dxftype()
        if kind in _ANNOTATIONS:
            continue
        if kind not in _CURVES:
            raise DxfPocketError(f"{kind} (handle {e.dxf.handle}) is not a curve this reader can cut; explode it or move it off the layer")
        if kind == "LINE":
            s, t = e.dxf.start, e.dxf.end
            raw_lines.append(((s.x * scale, s.y * scale), (t.x * scale, t.y * scale), e.dxf.handle))
            continue
        out.append((f"{kind} (handle {e.dxf.handle})", _loop(e, scale)))
    out.extend(_chain_lines(raw_lines))
    if not out:
        raise DxfPocketError(f"No closed curves found on layer {layer!r}" if layer is not None else "No closed curves found")
    return out


def _check(tagged: List[Tuple[str, Loop]]) -> List[Polygon]:
    polys = []
    for tag, pts in tagged:
        poly = Polygon(pts)
        if not poly.is_valid or poly.area <= 0:
            raise DxfPocketError(f"{tag} crosses itself or has no area")
        minx, miny, maxx, maxy = poly.bounds
        if max(maxx - minx, maxy - miny) > MAX_EXTENT_MM:
            raise DxfPocketError(
                f"{tag} is {max(maxx - minx, maxy - miny):.0f} mm across after unit scaling, "
                f"larger than {MAX_EXTENT_MM:.0f} mm; check the file's drawing units ($INSUNITS)"
            )
        polys.append(poly)
    for i in range(len(polys)):
        for j in range(i + 1, len(polys)):
            if polys[i].exterior.intersects(polys[j].exterior):
                raise DxfPocketError(f"{tagged[i][0]} and {tagged[j][0]} cross or touch")
    return polys


def _key(pts: Loop):
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return (round(min(ys), 6), round(min(xs), 6), round(max(ys), 6), round(max(xs), 6))


def read_pockets(dxf_bytes: bytes, layer: Optional[str], warnings: Optional[List[str]] = None) -> List[PocketLoops]:
    """Pockets drawn on ``layer`` (None: every layer), in mm. See module doc."""
    doc = _read_doc(dxf_bytes)
    tagged = _loops(doc, layer, _scale(doc, warnings))
    polys = _check(tagged)
    containers = [[j for j, q in enumerate(polys) if j != i and q.contains(p)] for i, p in enumerate(polys)]
    pockets = {i: [] for i, c in enumerate(containers) if len(c) % 2 == 0}
    for i, c in enumerate(containers):
        if len(c) % 2 == 1:
            parent = min(c, key=lambda j: polys[j].area)
            pockets[parent].append(tagged[i][1])
    result = [(tagged[i][1], sorted(isl, key=_key)) for i, isl in pockets.items()]
    return sorted(result, key=lambda pk: _key(pk[0]))
