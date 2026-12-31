"""Holding tabs measured along a closed cutter path.

A tab is one raised span of the requested width, including where that span
crosses a vertex. Width is path distance, not the straight line between the
endpoints. Centres sit at half-spacing. The width must stay strictly inside
that spacing, so the spans stay separate and none of them crosses station
zero. A request that cannot do that is refused before a program is written.
Zero tabs is not a mode. The span count is what a program emits, and the
header reports that count.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence
from app.util.gcode.comment import gcode_comment

Point = tuple[float, float]
Segment = tuple[Point, Point, float, float]
# A gap this small is the same tab twice. G-code is written to 0.001 mm.
_DISTINCT_GAP_MM = 1e-6


class HoldingTabLayoutError(ValueError):
    """The request is not one distinct raised span per tab."""


@dataclass(frozen=True)
class HoldingSpan:
    """One raised visit, as distances along the closed path."""

    start_mm: float
    end_mm: float


def tab_header(count: int, width_mm: float, height_mm: float) -> str:
    """The perimeter header line. ``count`` is the number of raised spans."""
    return gcode_comment(f" Tabs: {count} x {width_mm}mm wide x {height_mm}mm tall ")


def span_covers_start(spans: Sequence[HoldingSpan]) -> bool:
    """True when travel begins inside a tab, so the plunge stays at tab height."""
    return any(span.start_mm <= 1e-9 for span in spans)


def plunge_z_for_tab(cut_z: float, tab_z: float, spans: Sequence[HoldingSpan]) -> float:
    """Start Z for a tab pass. A tab plane at or below the cut is not a plunge."""
    if _above_cut(cut_z, tab_z) and span_covers_start(spans):
        return tab_z
    return cut_z


def plan_holding_spans(
    path: Sequence[Point],
    tab_count: int,
    tab_width_mm: float,
) -> tuple[float, tuple[HoldingSpan, ...]]:
    """Place ``tab_count`` centres at half-spacing and keep each width along the path.

    ``tab_count`` is an integer of at least 1. Zero is not a no-tabs mode.
    ``tab_width_mm`` is a positive length strictly shorter than
    ``perimeter / tab_count``. A wider request touches, overlaps, or covers
    the contour, and is refused.
    """
    _require_count(tab_count)
    _require_width(tab_width_mm)
    _segments, perimeter = closed_segments(path)
    if perimeter <= 0:
        raise HoldingTabLayoutError("holding tabs need a closed path with positive length")
    spacing = perimeter / tab_count
    if tab_width_mm >= spacing - _DISTINCT_GAP_MM:
        raise HoldingTabLayoutError(
            f"tab width {tab_width_mm} mm meets or overlaps the next tab "
            f"on a {perimeter:.3f} mm path ({tab_count} tabs, spacing {spacing:.3f} mm)"
        )
    return perimeter, _intervals(perimeter, tab_count, tab_width_mm)


def append_holding_pass(
    lines: list[str],
    path: Sequence[Point],
    spans: Sequence[HoldingSpan],
    *,
    cut_z: float,
    tab_z: float,
    feed_xy: float,
    feed_z: float,
) -> int:
    """Write one closed pass. The caller has already plunged. Returns the lift count.

    ``tab_z`` is commanded only when it is above ``cut_z``. A plane at or
    below the cut would move the tool down, so this pass stays at the cut.
    """
    if not _above_cut(cut_z, tab_z):
        spans = ()
    segments, perimeter = closed_segments(path)
    if perimeter <= 0:
        return 0
    cuts = _boundaries(perimeter, spans)
    start = segments[0][0]
    last = (f"{start[0]:.3f}", f"{start[1]:.3f}")
    raised = _covered((cuts[0] + cuts[1]) / 2.0, spans)
    lifts = 1 if raised else 0
    for start_mm, end_mm in zip(cuts, cuts[1:]):
        if end_mm - start_mm <= 1e-9:
            continue
        want = _covered((start_mm + end_mm) / 2.0, spans)
        if want != raised:
            level = tab_z if want else cut_z
            lines.append(f"G1 Z{level:.3f} F{feed_z:.0f}")
            if want:
                lifts += 1
            raised = want
        for point in polyline_between(segments, perimeter, start_mm, end_mm)[1:]:
            formatted = (f"{point[0]:.3f}", f"{point[1]:.3f}")
            if formatted == last:
                continue
            lines.append(f"G1 X{formatted[0]} Y{formatted[1]} F{feed_xy:.0f}")
            last = formatted
    return lifts


def closed_segments(path: Sequence[Point]) -> tuple[list[Segment], float]:
    """Edges of a closed ring and its length. A repeated closing vertex is dropped."""
    points = [(float(x), float(y)) for x, y in path]
    if len(points) >= 2 and points[0] == points[-1]:
        points = points[:-1]
    segments: list[Segment] = []
    distance = 0.0
    count = len(points)
    for index in range(count):
        start = points[index]
        end = points[(index + 1) % count]
        length = math.hypot(end[0] - start[0], end[1] - start[1])
        if length <= 1e-12:
            continue
        segments.append((start, end, length, distance))
        distance += length
    return segments, distance


def polyline_between(
    segments: Sequence[Segment],
    perimeter: float,
    start_mm: float,
    end_mm: float,
) -> list[Point]:
    """Points from ``start_mm`` to ``end_mm``, including vertices strictly inside."""
    points = [point_at(segments, perimeter, start_mm)]
    for _start, end, length, distance in segments:
        vertex = distance + length
        if vertex >= perimeter - 1e-9:
            break
        if start_mm + 1e-9 < vertex < end_mm - 1e-9:
            points.append(end)
    finish = point_at(segments, perimeter, end_mm)
    if math.hypot(finish[0] - points[-1][0], finish[1] - points[-1][1]) > 1e-9:
        points.append(finish)
    return points


def point_at(segments: Sequence[Segment], perimeter: float, distance: float) -> Point:
    """The point at ``distance`` along the ring. Both ends are the start point."""
    if not segments or distance <= 1e-12 or distance >= perimeter - 1e-12:
        return segments[0][0]
    for start, end, length, origin in segments:
        if distance <= origin + length + 1e-12:
            ratio = min(1.0, max(0.0, (distance - origin) / length))
            return (
                start[0] + ratio * (end[0] - start[0]),
                start[1] + ratio * (end[1] - start[1]),
            )
    return segments[0][0]


def _require_count(tab_count: int) -> None:
    if isinstance(tab_count, bool) or not isinstance(tab_count, int) or tab_count < 1:
        raise HoldingTabLayoutError(
            "tab_count must be an integer >= 1; zero is not a no-tabs mode"
        )


def _require_width(tab_width_mm: float) -> None:
    if isinstance(tab_width_mm, bool) or not isinstance(tab_width_mm, (int, float)):
        raise HoldingTabLayoutError("tab_width_mm must be a positive length")
    if not math.isfinite(tab_width_mm) or tab_width_mm <= 0:
        raise HoldingTabLayoutError("tab_width_mm must be a positive length")


def _above_cut(cut_z: float, tab_z: float) -> bool:
    return math.isfinite(tab_z) and tab_z > cut_z + 1e-9


def _intervals(perimeter: float, tab_count: int, tab_width_mm: float) -> tuple[HoldingSpan, ...]:
    """One in-range span per tab. Half-spacing keeps every span off station zero."""
    half = tab_width_mm / 2.0
    spacing = perimeter / tab_count
    return tuple(
        HoldingSpan((index + 0.5) * spacing - half, (index + 0.5) * spacing + half)
        for index in range(tab_count)
    )


def _boundaries(perimeter: float, spans: Sequence[HoldingSpan]) -> list[float]:
    cuts = [0.0, perimeter]
    for span in spans:
        cuts.append(span.start_mm)
        cuts.append(span.end_mm)
    ordered: list[float] = []
    for cut in sorted(cuts):
        if not ordered or cut - ordered[-1] > 1e-9:
            ordered.append(cut)
    return ordered


def _covered(distance: float, spans: Sequence[HoldingSpan]) -> bool:
    return any(span.start_mm - 1e-9 <= distance <= span.end_mm + 1e-9 for span in spans)
