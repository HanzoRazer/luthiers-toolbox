"""Judge a finished G-code program by reading its text (POCKET-ACCEPT).

Deliberately shares no code with the planners, the post-processors or
app/util/gcode: the thing being measured must not supply the measuring method.
Test-only. Never import this from app/.

Handoff rev2 Appendix A, with read_program and judge_pocket split into helpers
only to meet the repository's complexity limit of 15 (scanned in tests/ too).
Behaviour is identical to Appendix A: checked against it on the Appendix B
corpus plus generated variants (see the PR).
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import List, Sequence, Tuple

XY = Tuple[float, float]
XYZ = Tuple[float, float, float]
EPS = 1e-6

GRBL_G = {0, 1, 2, 3, 4, 10, 17, 18, 19, 20, 21, 28, 30, 38.2, 38.3, 38.4, 38.5, 40,
          43.1, 49, 53, 54, 55, 56, 57, 58, 59, 61, 80, 90, 91, 91.1, 92, 93, 94}
GRBL_M = {0, 1, 2, 3, 4, 5, 8, 9, 30}
#: Codes this reader models. Anything else is reported, never skipped in silence.
MODELLED_G = {0, 1, 2, 3, 4, 17, 20, 21, 40, 49, 54, 80, 90, 94}


@dataclass(frozen=True)
class Seg:
    line: int
    a: XYZ
    b: XYZ
    rapid: bool
    feed: float
    spindle: bool

    @property
    def moves_xy(self) -> bool:
        return math.dist(self.a[:2], self.b[:2]) > EPS


@dataclass
class Program:
    segs: List[Seg] = field(default_factory=list)
    faults: List[str] = field(default_factory=list)


def _arc(a: XYZ, b: XYZ, i: float, j: float, cw: bool, tol: float = 0.002) -> List[XYZ]:
    cx, cy = a[0] + i, a[1] + j
    r = math.hypot(i, j)
    t0, t1 = math.atan2(a[1] - cy, a[0] - cx), math.atan2(b[1] - cy, b[0] - cx)
    sweep = t1 - t0
    if cw and sweep >= -EPS:
        sweep -= 2 * math.pi
    if not cw and sweep <= EPS:
        sweep += 2 * math.pi
    step = 2 * math.acos(max(-1.0, 1 - tol / max(r, tol)))
    n = max(2, math.ceil(abs(sweep) / step))
    pts = [(cx + r * math.cos(t0 + sweep * k / n), cy + r * math.sin(t0 + sweep * k / n),
            a[2] + (b[2] - a[2]) * k / n) for k in range(1, n)]
    return pts + [b]


class _Reader:
    """State of one pass over a program. Split from Appendix A's read_program
    only to meet the repo's complexity limit (15); behaviour is unchanged."""

    def __init__(self, dialect: str, start_z: float):
        self.p = Program()
        self.dialect = dialect
        self.pos: XYZ = (0.0, 0.0, start_z)
        self.motion = None
        self.scale = None
        self.feed = 0.0
        self.spindle = False
        self.ended = False
        self.xy_known = False
        self.x_known = False
        self.y_known = False
        self.z_known = False

    def fault(self, text: str) -> None:
        self.p.faults.append(text)

    def words(self, n: int, raw: str):
        line = re.sub(r"\([^)]*\)", "", raw).split(";")[0].strip().upper()
        if not line or line == "%":
            return None
        words = re.findall(r"([A-Z])\s*([-+]?\d*\.?\d+)", line)
        if re.sub(r"[A-Z]\s*[-+]?\d*\.?\d+|\s", "", line) or not words:
            self.fault(f"L{n} unreadable: {raw!r}")
            return None
        return words

    def codes(self, n: int, gs: List[float], ms: List[float]) -> None:
        if self.dialect == "GRBL":
            self.p.faults += [f"L{n} G{g:g} not supported by GRBL" for g in gs if g not in GRBL_G]
            self.p.faults += [f"L{n} M{m:g} not supported by GRBL" for m in ms if m not in GRBL_M]
        self.p.faults += [f"L{n} G{g:g} not modelled; INCONCLUSIVE" for g in gs if g not in MODELLED_G]

    def modes(self, n: int, gs: List[float], w: dict) -> None:
        for g in gs:
            if g in (20, 21):
                new = 25.4 if g == 20 else 1.0
                if self.scale is not None and self.scale != new:
                    self.fault(f"L{n} unit code changed to G{g:g} mid-program")
                self.scale = new
            elif g in (0, 1, 2, 3):
                self.motion = int(g)
        if "F" in w:
            self.feed = w["F"] * (self.scale or 1.0)

    def spindle_after(self, ms: List[float]) -> bool:
        spindle_next = self.spindle
        if 3 in ms or 4 in ms:
            spindle_next = True
        if 5 in ms or 2 in ms or 30 in ms:
            spindle_next = False
        return spindle_next

    def known(self, n: int, w: dict, new: XYZ) -> None:
        if not self.z_known and ("X" in w or "Y" in w):
            self.fault(f"L{n} XY move before Z is known")
        self.z_known = self.z_known or "Z" in w
        # POCKET-R8a2: X and Y each become known when first given, on any line
        # (this used to need both on one line: a false "cuts before XY is known").
        self.x_known = self.x_known or "X" in w
        self.y_known = self.y_known or "Y" in w
        self.xy_known = self.x_known and self.y_known
        if self.motion != 0 and self.feed <= 0:
            self.fault(f"L{n} feed move with no feed rate")
        if self.motion != 0 and min(self.pos[2], new[2]) < -EPS and not self.xy_known:
            self.fault(f"L{n} cuts before XY is known")

    def chain(self, n: int, w: dict, new: XYZ) -> List[XYZ]:
        if self.motion not in (2, 3):
            return [new]
        if "I" not in w and "J" not in w:
            self.fault(f"L{n} arc without I/J; INCONCLUSIVE")
            return [new]
        pos, scale = self.pos, self.scale
        i, j = w.get("I", 0) * scale, w.get("J", 0) * scale
        r0 = math.hypot(i, j)
        r1 = math.hypot(new[0] - pos[0] - i, new[1] - pos[1] - j)
        if abs(r0 - r1) > 0.005 and (abs(r0 - r1) > 0.5 or abs(r0 - r1) > 0.001 * r0):
            self.fault(f"L{n} arc end off its circle by {abs(r0 - r1):.3f} mm")
        return _arc(pos, new, i, j, self.motion == 2)

    def segment(self, n: int, q: XYZ, spindle_next: bool) -> None:
        seg = Seg(n, self.pos, q, self.motion == 0, self.feed, spindle_next)
        low = min(seg.a[2], seg.b[2]) < -EPS
        if low and seg.rapid and (seg.moves_xy or seg.b[2] < seg.a[2] - EPS):
            self.fault(f"L{n} rapid below Z0")
        if low and not seg.rapid and not seg.spindle:
            self.fault(f"L{n} cuts with the spindle off")
        self.p.segs.append(seg)
        self.pos = q

    def move(self, n: int, w: dict, spindle_next: bool) -> None:
        if self.scale is None:
            self.fault(f"L{n} moves before any unit code")
            self.scale = 1.0
        if self.motion is None:
            self.fault(f"L{n} coordinates with no motion mode")
            self.motion = 1
        new = tuple(w[k] * self.scale if k in w else self.pos[q] for q, k in enumerate("XYZ"))
        self.known(n, w, new)
        for q in self.chain(n, w, new):
            self.segment(n, q, spindle_next)

    def line(self, n: int, raw: str) -> None:
        words = self.words(n, raw)
        if words is None:
            return
        if self.ended:
            self.fault(f"L{n} code after program end: {raw!r}")
        gs = [float(v) for k, v in words if k == "G"]
        ms = [float(v) for k, v in words if k == "M"]
        w = {k: float(v) for k, v in words if k not in "GM"}
        self.codes(n, gs, ms)
        self.modes(n, gs, w)
        spindle_next = self.spindle_after(ms)
        if any(k in w for k in "XYZ") and 4 not in gs:
            self.move(n, w, spindle_next)
        self.spindle = spindle_next
        self.ended = self.ended or 2 in ms or 30 in ms


def read_program(text: str, dialect: str = "GRBL", start_z: float = 50.0) -> Program:
    """Parse to straight segments in mm. Every problem is recorded in .faults."""
    reader = _Reader(dialect, start_z)
    for n, raw in enumerate(text.splitlines(), 1):
        reader.line(n, raw)
    if not reader.ended:
        reader.fault("no M2/M30 at the end")
    if reader.pos[2] < -EPS:
        reader.fault("program ends below Z0")
    return reader.p


def reachable_region(boundary: Sequence[XY], islands: Sequence[Sequence[XY]], tool_d: float, margin: float):
    """Area the tool can clear: the ORIGINAL pocket inset by r + margin, expanded by r."""
    from shapely.geometry import Polygon

    r = tool_d / 2
    return Polygon(boundary, [list(i) for i in islands]).buffer(-(r + margin), quad_segs=64).buffer(r, quad_segs=64)


def _depth_faults(prog: Program, cuts: List[Seg], z_final: float, stepdown: float) -> Tuple[List[str], List[float]]:
    out: List[str] = []
    want_n = max(1, math.ceil(abs(z_final) / stepdown - 1e-9))
    want = [round(-min(k * stepdown, abs(z_final)), 4) for k in range(1, want_n + 1)]
    got = sorted({round(s.b[2], 4) for s in cuts}, reverse=True)
    if got != want:
        out.append(f"depths {got}, wanted {want}")
    deepest = min((min(s.a[2], s.b[2]) for s in prog.segs), default=0.0)
    if deepest < z_final - 0.001:
        out.append(f"goes to Z{deepest:.3f}, deeper than {z_final}")
    for s in cuts:
        if abs(s.a[2] - s.b[2]) > EPS:
            out.append(f"L{s.line} ramps in Z while cutting; INCONCLUSIVE")
            break
    return out, want


def _coverage_faults(sweep, want: List[float], reach, r: float) -> List[str]:
    from shapely.ops import unary_union

    out: List[str] = []
    for z in want:  # each depth on its own: a union over depths hides a missing pass
        level = [g.buffer(r, quad_segs=64) for s, g in sweep if abs(s.b[2] - z) < 0.001]
        pct = 100 * unary_union(level).intersection(reach).area / reach.area if level else 0.0
        if pct < 99.9:
            out.append(f"Z{z}: cleared {pct:.2f}% of reachable, limit 99.9%")
    return out


def _outside_faults(sweep, plunges: List[Seg], pocket, r: float) -> List[str]:
    from shapely.geometry import Point
    from shapely.ops import unary_union

    everything = unary_union([g.buffer(r, quad_segs=64) for _, g in sweep]
                             + [Point(s.b[:2]).buffer(r, quad_segs=64) for s in plunges])
    outside = everything.difference(pocket.buffer(0.05, quad_segs=64)).area
    return [f"cuts {outside:.3f} mm2 outside the pocket"] if outside > 1e-6 else []


def _feed_faults(plunges: List[Seg], cuts: List[Seg], feed_xy: float, feed_z: float, min_feed_ratio: float) -> List[str]:
    out: List[str] = []
    bad = sorted({s.feed for s in plunges if abs(s.feed - feed_z) > 0.5})
    if bad:
        out.append(f"plunge feeds {bad}, wanted {feed_z}")
    bad = sorted({s.feed for s in cuts if not (feed_xy * min_feed_ratio - 0.5 <= s.feed <= feed_xy + 0.5)})
    if bad:
        out.append(f"cutting feeds {bad[:5]}, wanted {feed_xy * min_feed_ratio:g} to {feed_xy:g}")
    return out


def judge_pocket(text: str, *, boundary: Sequence[XY], islands: Sequence[Sequence[XY]] = (),
                 tool_d: float, margin: float, z_final: float, stepdown: float,
                 feed_xy: float, feed_z: float, dialect: str = "GRBL", min_feed_ratio: float = 1.0) -> List[str]:
    """Every way the program breaks the acceptance limits. [] means it passed."""
    from shapely.geometry import LineString, Polygon

    prog = read_program(text, dialect)
    r = tool_d / 2
    pocket = Polygon(boundary, [list(i) for i in islands])
    cuts = [s for s in prog.segs if not s.rapid and s.moves_xy and min(s.a[2], s.b[2]) < -EPS]
    depth_out, want = _depth_faults(prog, cuts, z_final, stepdown)
    out = list(prog.faults) + depth_out
    sweep = [(s, LineString([s.a[:2], s.b[:2]])) for s in cuts]
    if not sweep:
        return out + ["cuts nothing"]
    plunges = [s for s in prog.segs if not s.moves_xy and s.b[2] < s.a[2] - EPS and s.b[2] < -EPS]
    out += _outside_faults(sweep, plunges, pocket, r)
    reach = reachable_region(boundary, islands, tool_d, margin)
    if reach.is_empty:
        return out + ["tool does not fit the pocket"]
    out += _coverage_faults(sweep, want, reach, r)
    out += _feed_faults(plunges, cuts, feed_xy, feed_z, min_feed_ratio)
    return list(dict.fromkeys(out))
