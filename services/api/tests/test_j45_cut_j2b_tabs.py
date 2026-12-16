"""J2b: a holding tab is one raised span of the requested width along the path.

Baseline on main 3b52fbce, before this change. The old writer clipped a tab
to the segment that held its centre (``max(0, ...)`` / ``min(1, ...)``) and
emitted at most one tab per segment, then left ``tab_idx`` behind so later
tabs were skipped.

What that commit actually did:

- J-45 tool-centre path, fixture start (0, -3.175), 8 tabs: 8 lifts, not a
  count collapse. Every span was clipped, 5.769 to 7.903 mm instead of 15.
- The same path at 2/4/6/8/12/16/24 tabs missed none, and 70 of those 72
  spans were shorter than 14.5 mm.
- Dreadnought, tool 6.35 mm, 8 tabs: 3 lifts and 5 missed, because one
  segment held two centres. A 100 mm square with 8 tabs emitted 1 lift.
- At the readiness record's settings (tool 6.0 mm, depth 12 mm, stepdown
  3 mm) the old "8/12/16/24 all collapse to 4 lifts in a 95-line program"
  does not reproduce. Counts of ``G1 Z-9`` were 7, 13, 19, 19, 19, 25, 7
  for requests 2, 4, 6, 8, 12, 16, 24, and the programs were 186 to 222
  lines. The header still named the request. ``Z-9`` is both the tab plane
  and a pass depth, so that word count is not a lift count.

Station 0 is the neck-end tool centre (0, -3.175). These tests place the
J-45 path on that start. A dreadnought program uses the same start in the
v5 frame and is checked by spacing along its own travel.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

import pytest

from app.generators.acoustic_body_generator import AcousticBodyGenerator
from app.generators.acoustic_contour_offset import offset_closed_contour
from app.generators.acoustic_cut_direction import orient_cut_travel, signed_area
from app.generators.acoustic_holding_tabs import (
    append_holding_pass,
    plan_holding_spans,
    span_covers_start,
)
from app.instrument_geometry.body.j45_datum import sample_perimeter
from app.instrument_geometry.body.j45_output import PREVIEW_CHORD_ERROR_MM
from app.instrument_geometry.body.j45_v5 import resolve_brunel_v5
from app.instrument_geometry.datum import DatumContractError

FIXTURE = Path(__file__).parent / "cam" / "fixtures" / "acoustic" / "j45_body_tab_section_a.json"
REFERENCE_LENGTH_MM = 1560.890
WIDTH_MM = 15.0
HEIGHT_MM = 3.0
TOTAL_DEPTH_MM = 10.0
STEPDOWN_MM = 4.0
TAB_Z = -TOTAL_DEPTH_MM + HEIGHT_MM
# Three decimal places on each vertex. A 15 mm span is a handful of chords.
WIDTH_TOLERANCE_MM = 0.05
CENTRE_TOLERANCE_MM = 0.1
SPACING_TOLERANCE_MM = 0.2
COUNTS = (2, 4, 6, 8, 12, 16, 24)
WORD = re.compile(r"([XYZ])(-?\d+(?:\.\d+)?)")


def _fixture() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _rotate_to(path: list[tuple[float, float]], target: tuple[float, float]) -> list[tuple[float, float]]:
    """Reindex a closed ring so station 0 is the point nearest ``target``."""
    count = len(path)
    best: tuple[float, int, float] | None = None
    for index in range(count):
        x0, y0 = path[index]
        x1, y1 = path[(index + 1) % count]
        dx, dy = x1 - x0, y1 - y0
        length = math.hypot(dx, dy)
        if length == 0:
            continue
        ratio = ((target[0] - x0) * dx + (target[1] - y0) * dy) / (length * length)
        ratio = min(1.0, max(0.0, ratio))
        point = (x0 + ratio * dx, y0 + ratio * dy)
        error = math.hypot(point[0] - target[0], point[1] - target[1])
        if best is None or error < best[0]:
            best = (error, index, ratio)
    assert best is not None
    _error, index, ratio = best
    x0, y0 = path[index]
    x1, y1 = path[(index + 1) % count]
    start = (x0 + ratio * (x1 - x0), y0 + ratio * (y1 - y0))
    rotated = [start, *path[index + 1 :], *path[: index + 1]]
    if math.hypot(rotated[0][0] - rotated[1][0], rotated[0][1] - rotated[1][1]) < 1e-9:
        rotated = rotated[1:]
    return rotated


def _j45_tool_centre_path() -> list[tuple[float, float]]:
    """Brunel v5 outside offset, CCW, station 0 at the fixture start."""
    outline = sample_perimeter(resolve_brunel_v5().perimeter, PREVIEW_CHORD_ERROR_MM)
    path = offset_closed_contour(outline, 3.175)
    assert signed_area(path) > 0
    return _rotate_to(path, (0.0, -3.175))


def _emit_tab_pass(path, spans, cut_z: float) -> tuple[str, int]:
    lines = [f"( Pass 1/1: Z = {cut_z:.3f} )"]
    plunge = TAB_Z if span_covers_start(spans) else cut_z
    lines.append(f"G1 Z{plunge:.3f} F500")
    lifts = append_holding_pass(
        lines, path, spans, cut_z=cut_z, tab_z=TAB_Z, feed_xy=1500.0, feed_z=500.0,
    )
    return "\n".join(lines), lifts


def _passes(program: str) -> list[list[str]]:
    chunks: list[list[str]] = []
    current: list[str] = []
    for line in program.splitlines():
        if line.startswith("( Pass "):
            if current:
                chunks.append(current)
            current = [line]
        else:
            current.append(line)
    if current:
        chunks.append(current)
    return [chunk for chunk in chunks if chunk[0].startswith("( Pass ")]


def _at_tab_plane(level: float | None, tab_z: float) -> bool:
    return level is not None and abs(level - tab_z) <= 5e-4


def _motion_words(line: str) -> dict[str, float] | None:
    if line.startswith("G0") or line.startswith("G1"):
        return {axis: float(value) for axis, value in WORD.findall(line)}
    return None


def _raised_spans(lines: list[str], tab_z: float) -> list[list[tuple[float, float]]]:
    """XY travel while Z is already at the tab plane. A drop starts a new span."""
    x = y = z = None
    spans: list[list[tuple[float, float]]] = []
    active: list[tuple[float, float]] | None = None
    for line in lines:
        words = _motion_words(line)
        if words is None:
            continue
        next_x = words.get("X", x)
        next_y = words.get("Y", y)
        next_z = words.get("Z", z)
        if line.startswith("G0") or not _at_tab_plane(next_z, tab_z):
            active = None
        elif _moving_on_plane(line, words, z, tab_z):
            active = _extend_span(spans, active, (x, y), (next_x, next_y))
        x, y, z = next_x, next_y, next_z
    return spans


def _moving_on_plane(line: str, words: dict[str, float], z: float | None, tab_z: float) -> bool:
    moved = "X" in words or "Y" in words
    return moved and _at_tab_plane(z, tab_z) and line.startswith("G1")


def _extend_span(spans, active, start, end):
    if active is None:
        active = [start]
        spans.append(active)
    active.append(end)
    return active


def _length(points: list[tuple[float, float]]) -> float:
    return sum(
        math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(points, points[1:])
    )


def _centre(points: list[tuple[float, float]]) -> tuple[float, float]:
    half = _length(points) / 2.0
    walked = 0.0
    for start, end in zip(points, points[1:]):
        step = math.hypot(end[0] - start[0], end[1] - start[1])
        if walked + step >= half - 1e-9:
            ratio = 0.0 if step == 0 else (half - walked) / step
            return (
                start[0] + ratio * (end[0] - start[0]),
                start[1] + ratio * (end[1] - start[1]),
            )
        walked += step
    return points[-1]


def _assert_full_widths(spans: list[list[tuple[float, float]]]) -> None:
    for span in spans:
        assert _length(span) == pytest.approx(WIDTH_MM, abs=WIDTH_TOLERANCE_MM)


def _dreadnought_program(tab_count: int) -> str:
    generator = AcousticBodyGenerator.from_style("dreadnought", spindle_rpm=12000)
    return generator.generate_perimeter_gcode(
        tool_diameter_mm=6.35,
        total_depth_mm=TOTAL_DEPTH_MM,
        stepdown_mm=STEPDOWN_MM,
        tab_count=tab_count,
        tab_width_mm=WIDTH_MM,
        tab_height_mm=HEIGHT_MM,
        cut_direction="climb",
    )


def test_section_a_records_its_source_and_leaves_the_mould_out() -> None:
    body = FIXTURE.read_text(encoding="utf-8")
    record = json.loads(body)
    assert record["source_commit"] == "3b52fbce5153c644390719075e4e5e87a405f1ae"
    assert record["original_json_sha256_16"] == "01af83069dc1048c"
    assert "Row 126 closed" in record["station_zero"]
    assert "B_mould" not in body
    section = record["A_body_outside_cut"]
    assert section["tabs_requested"] == {
        "tab_count": 8, "tab_width_mm": 15.0, "tab_height_mm": 3.0,
    }
    assert section["tool_centre_path"]["length_mm"] == REFERENCE_LENGTH_MM
    assert len(section["expected_tabs"]) == 8


def test_j45_eight_tabs_match_the_fixture_stations() -> None:
    path = _j45_tool_centre_path()
    _perimeter, spans = plan_holding_spans(path, 8, WIDTH_MM)
    assert abs(_perimeter - REFERENCE_LENGTH_MM) < 0.2
    assert len(spans) == 8
    expected = _fixture()["A_body_outside_cut"]["expected_tabs"]
    for cut_z in (-8.0, -10.0):
        program, lifts = _emit_tab_pass(path, spans, cut_z)
        raised = _raised_spans(program.splitlines(), TAB_Z)
        assert lifts == 8
        assert len(raised) == 8
        _assert_full_widths(raised)
        for span, tab in zip(raised, expected):
            centre = _centre(span)
            assert math.hypot(centre[0] - tab["centre_xy"][0], centre[1] - tab["centre_xy"][1]) <= CENTRE_TOLERANCE_MM
    # The raised plane is the final cut plus the tab height, on both passes.
    program, _lifts = _emit_tab_pass(path, spans, -10.0)
    assert f"G1 Z{TAB_Z:.3f}" in program
    assert TAB_Z == pytest.approx(-10.0 + HEIGHT_MM)


def test_a_tab_crossing_a_joint_keeps_its_width_and_is_one_lift() -> None:
    # 500 mm ring. The first 15 mm tab is centred at 62.5 and the vertex at
    # 59.5 sits inside it. The old clip stopped at that vertex.
    path = [(0.0, 0.0), (59.5, 0.0), (200.0, 0.0), (200.0, 50.0), (0.0, 50.0)]
    _perimeter, spans = plan_holding_spans(path, 4, WIDTH_MM)
    assert len(spans) == 4
    program, lifts = _emit_tab_pass(path, spans, -10.0)
    raised = _raised_spans(program.splitlines(), TAB_Z)
    assert lifts == 4
    assert len(raised) == 4
    crossing = raised[0]
    xs = [point[0] for point in crossing]
    assert min(xs) < 59.5 < max(xs)
    assert any(abs(point[0] - 59.5) <= 0.001 and abs(point[1]) <= 0.001 for point in crossing)
    _assert_full_widths(raised)
    # No second lift: a Z word inside the raised run would have split it.
    assert program.count(f"G1 Z{TAB_Z:.3f}") == 4


def test_two_centres_in_one_segment_are_two_lifts() -> None:
    # 100 mm square, 8 tabs: two centres on each 100 mm side. On 3b52fbce
    # this emitted one lift and then skipped the rest.
    path = [(0.0, 0.0), (100.0, 0.0), (100.0, 100.0), (0.0, 100.0)]
    _perimeter, spans = plan_holding_spans(path, 8, WIDTH_MM)
    program, lifts = _emit_tab_pass(path, spans, -10.0)
    raised = _raised_spans(program.splitlines(), TAB_Z)
    assert len(spans) == 8
    assert lifts == 8
    assert len(raised) == 8
    _assert_full_widths(raised)


@pytest.mark.parametrize("tab_count", COUNTS)
def test_j45_requested_count_matches_lifts(tab_count: int) -> None:
    path = _j45_tool_centre_path()
    _perimeter, spans = plan_holding_spans(path, tab_count, WIDTH_MM)
    program, lifts = _emit_tab_pass(path, spans, -10.0)
    raised = _raised_spans(program.splitlines(), TAB_Z)
    assert len(spans) == tab_count
    assert lifts == tab_count
    assert len(raised) == tab_count
    _assert_full_widths(raised)


@pytest.mark.parametrize("tab_count", COUNTS)
def test_dreadnought_program_count_matches_its_header(tab_count: int) -> None:
    program = _dreadnought_program(tab_count)
    header = next(line for line in program.splitlines() if line.startswith("( Tabs:"))
    assert header == f"( Tabs: {tab_count} x {WIDTH_MM}mm wide x {HEIGHT_MM}mm tall )"
    passes = _passes(program)
    assert len(passes) == 3
    early = _raised_spans(passes[0], TAB_Z)
    assert early == []
    for tab_pass in passes[1:]:
        raised = _raised_spans(tab_pass, TAB_Z)
        assert len(raised) == tab_count
        _assert_full_widths(raised)


def test_dreadnought_tabs_keep_spacing_from_its_own_start() -> None:
    generator = AcousticBodyGenerator.from_style("dreadnought", spindle_rpm=12000)
    outline = generator._emission_outline()
    path = orient_cut_travel(
        generator._offset_path(outline.points, 3.175, framed=True), "climb", inside=False,
    )
    perimeter, spans = plan_holding_spans(path, 8, WIDTH_MM)
    program = _dreadnought_program(8)
    raised = _raised_spans(_passes(program)[-1], TAB_Z)
    assert len(raised) == len(spans) == 8
    stations = [_station(path, _centre(span)) for span in raised]
    stations.sort()
    gaps = [stations[index + 1] - stations[index] for index in range(7)]
    gaps.append(stations[0] + perimeter - stations[-1])
    spacing = perimeter / 8
    assert all(abs(gap - spacing) <= SPACING_TOLERANCE_MM for gap in gaps)


def test_a_pass_without_tabs_still_follows_the_path() -> None:
    generator = AcousticBodyGenerator.from_style("dreadnought", spindle_rpm=12000)
    outline = generator._emission_outline()
    path = orient_cut_travel(
        generator._offset_path(outline.points, 3.175, framed=True), "climb", inside=False,
    )
    program = _dreadnought_program(8)
    first = _passes(program)[0]
    assert "Z = -4.000" in first[0]
    travelled = []
    for line in first:
        if not line.startswith("G1"):
            continue
        words = dict(WORD.findall(line))
        if "X" in words:
            travelled.append((float(words["X"]), float(words["Y"])))
    expected = [(round(x, 3), round(y, 3)) for x, y in path[1:]]
    expected.append((round(path[0][0], 3), round(path[0][1], 3)))
    assert travelled == expected
    assert f"Z{TAB_Z:.3f}" not in "\n".join(first)


def test_blocked_j45_emits_no_program() -> None:
    generator = AcousticBodyGenerator.from_style(
        "j45", resolved_j45=resolve_brunel_v5(), spindle_rpm=12000,
    )
    with pytest.raises(DatumContractError) as refused:
        generator.generate_perimeter_gcode(
            cut_direction="climb",
            tab_count=8,
            tab_width_mm=WIDTH_MM,
            tab_height_mm=HEIGHT_MM,
        )
    assert refused.value.code == "provisional_evidence"


def _station(path: list[tuple[float, float]], point: tuple[float, float]) -> float:
    count = len(path)
    best = None
    distance = 0.0
    for index in range(count):
        x0, y0 = path[index]
        x1, y1 = path[(index + 1) % count]
        dx, dy = x1 - x0, y1 - y0
        length = math.hypot(dx, dy)
        if length == 0:
            continue
        ratio = ((point[0] - x0) * dx + (point[1] - y0) * dy) / (length * length)
        ratio = min(1.0, max(0.0, ratio))
        nearest = (x0 + ratio * dx, y0 + ratio * dy)
        error = math.hypot(nearest[0] - point[0], nearest[1] - point[1])
        if best is None or error < best[0]:
            best = (error, distance + ratio * length)
        distance += length
    assert best is not None and best[0] < 0.05
    return best[1]
