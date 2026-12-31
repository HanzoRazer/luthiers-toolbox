"""G-code for one J-45 mould half.

Job inputs have no defaults: measured stock thickness, tool diameter, spindle
speed, cut direction, the tolerance the cut half will be measured against,
peck, XY feed, plunge feed, stepdown, and tab bridge width. The one cutter
drills the 6.35 mm holes and cuts the contour, so any other diameter is
refused. The program drills the 14 holes with explicit G0/G1 pecks (GRBL and
DDCSV list ``canned_cycles: false``, so no G8x word is written), then cuts one
closed outside contour to the stock thickness plus a stated breakthrough. Any
pass below the tab top keeps the tabs. A tab centre is finite, within 1 mm of
the tool path, and its bridge-plus-tool span neither meets another span nor
the cavity edge. ``admits_evidence`` is not set. A program is not a measured
half.
"""

from __future__ import annotations

import math
from typing import Sequence

from ..cam.holding_tab_top import refuse_tab_top_at_stock_top
from ..cam.planner_input_error import PlannerInputError
from ..instrument_geometry.body.j45_mould import (
    BAND_MM,
    CAVITY_KEEP_OUT_MM,
    EAR_OUT_MM,
    EAR_PAST_MM,
    HOLE_DIAMETER_MM,
    TAB_HEIGHT_MM,
    MouldHalf,
    Point,
    build_half,
    fixed_tab_points,
    neck_joint_start,
    project_station,
    require_span_off_cavity,
    start_at,
    tool_centre_ring,
)
from ..instrument_geometry.body.j45_v5 import resolve_brunel_v5
from .acoustic_cut_direction import orient_cut_travel, require_defined_cut_direction
from .acoustic_holding_tabs import (
    HoldingSpan,
    append_holding_pass,
    closed_segments,
    plunge_z_for_tab,
    polyline_between,
)
from app.util.gcode.comment import gcode_comment

# Recorded with the mould fixture (final_depth_z -0.5). Peck, feeds, stepdown,
# and tab bridge width are job inputs; the header repeats each one.
BREAKTHROUGH_MM = 0.5
SAFE_Z_MM = 10.0
RAPID_Z_MM = 3.0
# A supplied centre farther than this is not a point on the tool path.
TAB_ON_PATH_MM = 1.0
# G-code is written to 0.001 mm. A gap this small is the same span twice.
_SPAN_GAP_MM = 1e-6
# A depth that is a whole number of steps is not one more step.
_STEP_SLACK = 1e-9


def generate_mould_half_gcode(
    half: str | None = None,
    stock_thickness_mm: float | None = None,
    tool_diameter_mm: float | None = None,
    spindle_rpm: int | None = None,
    cut_direction: str | None = None,
    acceptance_tolerance_mm: float | None = None,
    machine_profile_id: str | None = None,
    tab_centres: Sequence[Point] | None = None,
    *,
    peck_mm: float | None = None,
    feed_xy_mm_min: float | None = None,
    plunge_mm_min: float | None = None,
    stepdown_mm: float | None = None,
    tab_width_mm: float | None = None,
) -> str:
    """One half, bass or treble. Missing job inputs are refused before a move."""
    job = _job(
        half, stock_thickness_mm, tool_diameter_mm, spindle_rpm,
        cut_direction, acceptance_tolerance_mm, machine_profile_id,
    )
    job.update(_setup(peck_mm, feed_xy_mm_min, plunge_mm_min, stepdown_mm, tab_width_mm))
    supplied = _finite_centres(tab_centres)
    mould = build_half(resolve_brunel_v5(), job["half"])
    path = _oriented_path(mould, job)
    centres = _centres(mould, path, supplied)
    width = _span_width(job["tab_mm"], job["tool_mm"])
    _refuse_meeting_spans(path, centres, width)
    _refuse_cavity_tabs(path, centres, mould.cavity, width)
    spans = _spans(path, centres, width)
    passes = _steps(job["depth_mm"], job["stepdown_mm"])
    lines = _header(job, mould, passes, len(centres))
    _drills(lines, mould.holes, job)
    _contour(lines, path, spans, job, passes)
    lines.append(f"G0 Z{SAFE_Z_MM:.3f}")
    lines.append("M5 (Spindle off)")
    lines.append("M30 (Program end)")
    return "\n".join(lines)


def _job(half, thickness, diameter, rpm, direction, tolerance, profile_id) -> dict:
    side = _half(half)
    stock = _positive("stock_thickness_mm", thickness)
    tool = _hole_tool(diameter)
    tol = _positive("acceptance_tolerance_mm", tolerance)
    cut = require_defined_cut_direction(direction)
    spindle = _spindle_line(rpm, profile_id)
    # WO-TABTOP-1 (row 142): stock + breakthrough must be deeper than the tab.
    refuse_tab_top_at_stock_top(
        TAB_HEIGHT_MM, stock + BREAKTHROUGH_MM, units="mm", error=PlannerInputError,
    )
    return {
        "half": side,
        "stock_mm": stock,
        "tool_mm": tool,
        "radius_mm": tool / 2.0,
        "tolerance_mm": tol,
        "direction": cut,
        "spindle": spindle,
        "rpm": _rpm_word(spindle),
        "depth_mm": stock + BREAKTHROUGH_MM,
    }


def _setup(peck, feed_xy, plunge, stepdown, tab_width) -> dict:
    """Shop setup the program states and does not choose."""
    return {
        "peck_mm": _positive("peck_mm", peck),
        "feed_xy": _positive("feed_xy_mm_min", feed_xy),
        "plunge": _positive("plunge_mm_min", plunge),
        "stepdown_mm": _positive("stepdown_mm", stepdown),
        "tab_mm": _positive("tab_width_mm", tab_width),
    }


def _hole_tool(diameter) -> float:
    """The contour cutter also drills the holes, so it is the hole diameter."""
    tool = _positive("tool_diameter_mm", diameter)
    if abs(tool - HOLE_DIAMETER_MM) > 1e-9:
        raise PlannerInputError(
            f"tool_diameter_mm must be {HOLE_DIAMETER_MM} mm: the same cutter "
            f"drills the {HOLE_DIAMETER_MM} mm holes (got {tool})"
        )
    return tool


def _steps(depth_mm: float, step_mm: float) -> int:
    """Whole steps to ``depth_mm``; the last one may be short."""
    return max(1, math.ceil(depth_mm / step_mm - _STEP_SLACK))


def _oriented_path(mould: MouldHalf, job: dict) -> list[Point]:
    radius = job["radius_mm"]
    ring = start_at(tool_centre_ring(mould.part, radius), neck_joint_start(mould.side, radius))
    return orient_cut_travel(ring, job["direction"], inside=False, keep_start=True)


def _finite_centres(supplied: Sequence[Point] | None) -> tuple[Point, ...] | None:
    """Finite coordinates, before any mould geometry. ``None`` is the fixed plan."""
    if supplied is None:
        return None
    if isinstance(supplied, (str, bytes)) or not isinstance(supplied, Sequence):
        raise PlannerInputError("a tab centre needs two finite coordinates")
    if len(supplied) < 1:
        raise PlannerInputError("a mould half needs its tab plan; zero tabs is not a mode")
    return tuple(_finite_point(point) for point in supplied)


def _finite_point(point) -> Point:
    if isinstance(point, (str, bytes)) or not isinstance(point, Sequence) or len(point) != 2:
        raise PlannerInputError("a tab centre needs two finite coordinates")
    x_mm, y_mm = point[0], point[1]
    if (
        isinstance(x_mm, bool) or isinstance(y_mm, bool)
        or not isinstance(x_mm, (int, float)) or not isinstance(y_mm, (int, float))
        or not math.isfinite(x_mm) or not math.isfinite(y_mm)
    ):
        raise PlannerInputError("a tab centre needs two finite coordinates")
    return (float(x_mm), float(y_mm))


def _centres(mould: MouldHalf, path: list[Point], supplied: tuple[Point, ...] | None) -> tuple[Point, ...]:
    if supplied is None:
        return tuple(project_station(path, point)[1] for point in fixed_tab_points(mould))
    placed: list[Point] = []
    for centre in supplied:
        _station, nearest = project_station(path, centre)
        miss = math.hypot(centre[0] - nearest[0], centre[1] - nearest[1])
        if miss > TAB_ON_PATH_MM:
            raise PlannerInputError(
                "a tab centre must lie within 1.0 mm of the tool-centre path"
            )
        placed.append(nearest)
    return tuple(placed)


def _span_width(tab_mm: float, tool_mm: float) -> float:
    """Raised length along the tool path: the bridge plus the cutter."""
    return tab_mm + tool_mm


def _refuse_meeting_spans(path: list[Point], centres: Sequence[Point], width: float) -> None:
    """Refuse spans that overlap or touch. The emitter would otherwise merge them."""
    _segments, perimeter = closed_segments(path)
    stations = [project_station(path, centre)[0] for centre in centres]
    for index, left in enumerate(stations):
        for right in stations[index + 1:]:
            delta = abs(left - right)
            apart = min(delta, perimeter - delta)
            if apart <= width + _SPAN_GAP_MM:
                raise PlannerInputError(
                    "tab spans overlap or touch once the bridge and the tool width are applied"
                )


def _refuse_cavity_tabs(
    path: list[Point], centres: Sequence[Point], cavity: tuple[Point, ...], width: float,
) -> None:
    segments, perimeter = closed_segments(path)
    for centre in centres:
        station, _point = project_station(path, centre)
        for piece in _span_pieces(segments, perimeter, station, width):
            require_span_off_cavity(piece, cavity)


def _span_pieces(segments, perimeter: float, station: float, width: float) -> tuple[list[Point], ...]:
    half = width / 2.0
    start = station - half
    end = station + half
    if start >= 0.0 and end <= perimeter:
        return (polyline_between(segments, perimeter, start, end),)
    return (
        polyline_between(segments, perimeter, (start + perimeter) % perimeter, perimeter),
        polyline_between(segments, perimeter, 0.0, end % perimeter),
    )


def _spans(path: list[Point], centres: Sequence[Point], width: float) -> tuple[HoldingSpan, ...]:
    _segments, perimeter = closed_segments(path)
    spans: list[HoldingSpan] = []
    for centre in centres:
        station, _point = project_station(path, centre)
        spans.extend(_one_span(station, perimeter, width))
    return tuple(spans)


def _one_span(station: float, perimeter: float, width: float) -> tuple[HoldingSpan, ...]:
    half = width / 2.0
    start = station - half
    end = station + half
    if start >= 0.0 and end <= perimeter:
        return (HoldingSpan(start, end),)
    return (
        HoldingSpan((start + perimeter) % perimeter, perimeter),
        HoldingSpan(0.0, end % perimeter),
    )


def _header(job: dict, mould: MouldHalf, passes: int, tabs: int) -> list[str]:
    depth = job["depth_mm"]
    return [
        gcode_comment(f" J-45 MOULD HALF - {job['half'].upper()} "),
        "( Origin: v5 frame, neck-end centerline, +X bass, +Y neck to tail, mm )",
        gcode_comment(f" Half: {job['half']} "),
        f"( Stock thickness: {job['stock_mm']:.3f} mm, measured )",
        f"( Tool diameter: {job['tool_mm']:.3f} mm )",
        gcode_comment(f" Spindle: {job['rpm']} rpm "),
        gcode_comment(f" Cut direction: {job['direction']} "),
        f"( Acceptance tolerance: +/- {job['tolerance_mm']:.3f} mm; evidence not admitted )",
        f"( Breakthrough: {BREAKTHROUGH_MM:.3f} mm; Z0 top of stock; final Z {-depth:.3f} )",
        f"( Holes: 14 x {HOLE_DIAMETER_MM:.2f} mm, peck {job['peck_mm']:.3f} mm as G0/G1, "
        "no canned cycle; 12 registration, 2 joint pins )",
        gcode_comment(f" Contour: outside, closed, {passes} passes, stepdown {job['stepdown_mm']:.3f} mm "),
        gcode_comment(f" Tabs: {tabs} x {job['tab_mm']:.3f} mm bridge + {job['tool_mm']:.3f} mm tool, "
                      f"{TAB_HEIGHT_MM:.1f} mm tall; none on the cavity edge "),
        f"( Band {BAND_MM:.0f} mm; ears {EAR_OUT_MM:.0f} mm out, {EAR_PAST_MM:.0f} mm past the body )",
        f"( Part: {mould.width_mm:.3f} mm x {mould.length_mm:.3f} mm )",
        f"( Feeds: XY {job['feed_xy']:.0f} mm/min, plunge {job['plunge']:.0f} mm/min )",
        "( Bolt axes are not machined. One layer of one half. )",
        f"( Cavity keep-out: {CAVITY_KEEP_OUT_MM:.1f} mm from the plan line )",
        "",
        "G21 (Units: mm)",
        "G90 (Absolute positioning)",
        f"G0 Z{SAFE_Z_MM:.3f} (Safe height)",
        f"{job['spindle']} (Spindle on)",
        "G4 P2 (Dwell for spindle)",
        "",
    ]


def _drills(lines: list[str], holes: tuple[Point, ...], job: dict) -> None:
    """Each peck: rapid to R, feed one peck deeper, rapid back to R. No G8x word."""
    depths = _peck_depths(job["depth_mm"], job["peck_mm"])
    lines.append("( Operation 1: peck drill 14 holes )")
    for x_mm, y_mm in holes:
        lines.append(f"G0 Z{SAFE_Z_MM:.3f}")
        lines.append(f"G0 X{x_mm:.3f} Y{y_mm:.3f}")
        for z_mm in depths:
            lines.append(f"G0 Z{RAPID_Z_MM:.3f}")
            lines.append(f"G1 Z{z_mm:.3f} F{job['plunge']:.0f}")
        lines.append(f"G0 Z{RAPID_Z_MM:.3f}")
    lines.append("")


def _peck_depths(depth_mm: float, peck_mm: float) -> list[float]:
    """Peck bottoms below Z0, the last one at the final depth."""
    count = _steps(depth_mm, peck_mm)
    return [-min(peck_mm * (index + 1), depth_mm) for index in range(count)]


def _contour(lines, path, spans, job, passes: int) -> None:
    final_z = -job["depth_mm"]
    tab_z = final_z + TAB_HEIGHT_MM
    start = path[0]
    lines.append("( Operation 2: outside contour )")
    for index in range(passes):
        depth = -min(job["stepdown_mm"] * (index + 1), job["depth_mm"])
        lines.append(gcode_comment(f" Pass {index + 1}/{passes}: Z = {depth:.3f} "))
        lines.append(f"G0 Z{SAFE_Z_MM:.3f}")
        lines.append(f"G0 X{start[0]:.3f} Y{start[1]:.3f}")
        lines.append(f"G0 Z{RAPID_Z_MM:.3f}")
        # A pass below the tab top cuts the tabs away unless it rises over them.
        if index >= passes - 2 or depth < tab_z - _STEP_SLACK:
            plunge = plunge_z_for_tab(depth, tab_z, spans)
            lines.append(f"G1 Z{plunge:.3f} F{job['plunge']:.0f}")
            append_holding_pass(
                lines, path, spans, cut_z=depth, tab_z=tab_z,
                feed_xy=job["feed_xy"], feed_z=job["plunge"],
            )
        else:
            lines.append(f"G1 Z{depth:.3f} F{job['plunge']:.0f}")
            _trace(lines, path, job["feed_xy"])
        lines.append("")


def _trace(lines: list[str], path: list[Point], feed_xy: float) -> None:
    for x_mm, y_mm in path[1:]:
        lines.append(f"G1 X{x_mm:.3f} Y{y_mm:.3f} F{feed_xy:.0f}")
    lines.append(f"G1 X{path[0][0]:.3f} Y{path[0][1]:.3f} F{feed_xy:.0f}")


def _half(value) -> str:
    if value not in ("bass", "treble"):
        raise PlannerInputError("half is required and must be bass or treble (there is no default)")
    return value


def _positive(name: str, value) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        raise PlannerInputError(f"{name} is required and must be > 0 (there is no default)")
    return float(value)


def _spindle_line(rpm, profile_id: str | None) -> str:
    from .acoustic_body_generator import AcousticBodyGenerator, AcousticBodyStyle

    probe = AcousticBodyGenerator(
        style=AcousticBodyStyle.J45, spindle_rpm=rpm, machine_profile_id=profile_id,
    )
    return probe._required_spindle_line()


def _rpm_word(spindle: str) -> str:
    return spindle.split()[1][1:]
