"""Holding tabs measured along a closed cutter path.

A tab is one raised span of the requested width, including where that span
crosses a vertex. Width is path distance, not the straight line between the
endpoints. The span count is what a program emits, and the header reports
that count.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence

Point = tuple[float, float]
Segment = tuple[Point, Point, float, float]


@dataclass(frozen=True)
class HoldingSpan:
    """One raised visit, as distances along the closed path."""

    start_mm: float
    end_mm: float


def tab_header(count: int, width_mm: float, height_mm: float) -> str:
    """The perimeter header line. ``count`` is the number of raised spans."""
    return f"( Tabs: {count} x {width_mm}mm wide x {height_mm}mm tall )"


def span_covers_start(spans: Sequence[HoldingSpan]) -> bool:
    """True when travel begins inside a tab, so the plunge stays at tab height."""
    return any(span.start_mm <= 1e-9 for span in spans)


def plan_holding_spans(
    path: Sequence[Point],
    tab_count: int,
    tab_width_mm: float,
) -> tuple[float, tuple[HoldingSpan, ...]]:
    """Place ``tab_count`` centres at half-spacing and keep each width along the path."""
    _segments, perimeter = closed_segments(path)
    if perimeter <= 0 or tab_width_mm <= 0:
        return perimeter, ()
    return perimeter, _merge_intervals(_raw_intervals(perimeter, tab_count, tab_width_mm))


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
    """Write one closed pass. The caller has already plunged. Returns the lift count."""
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


def _raw_intervals(perimeter: float, tab_count: int, tab_width_mm: float) -> list[tuple[float, float]]:
    """One or two distance ranges per requested tab. A range may touch the seam."""
    if tab_width_mm >= perimeter:
        return [(0.0, perimeter)]
    half = tab_width_mm / 2.0
    spacing = perimeter / tab_count
    ranges: list[tuple[float, float]] = []
    for index in range(tab_count):
        centre = (index + 0.5) * spacing
        start = centre - half
        end = centre + half
        if start < 0.0:
            ranges.append((start + perimeter, perimeter))
            ranges.append((0.0, end))
        elif end > perimeter:
            ranges.append((start, perimeter))
            ranges.append((0.0, end - perimeter))
        else:
            ranges.append((start, end))
    return ranges


def _merge_intervals(ranges: Sequence[tuple[float, float]]) -> tuple[HoldingSpan, ...]:
    """Join ranges that meet or overlap so one continuous raise is one span."""
    ordered = sorted(ranges)
    merged: list[list[float]] = []
    for start, end in ordered:
        if merged and start <= merged[-1][1] + 1e-6:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return tuple(HoldingSpan(start, end) for start, end in merged if end - start > 1e-9)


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
