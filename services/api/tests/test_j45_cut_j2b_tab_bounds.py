"""Boundaries for the acoustic holding-tab contract.

Zero is not a no-tabs mode. A width that meets the next centre, or that
covers the path, is refused before a program exists. Half-spacing only
crosses station zero once the width exceeds the spacing, and that layout
is the one refused here. A tab plane at or below a pass cut is not a lift.
"""

from __future__ import annotations

import importlib
import math
import re

import pytest

from app.generators.acoustic_body_generator import AcousticBodyGenerator
from app.generators.acoustic_cut_direction import orient_cut_travel
from app.generators.acoustic_holding_tabs import (
    HoldingTabLayoutError,
    append_holding_pass,
    plan_holding_spans,
    plunge_z_for_tab,
)

BODY = "/api/cam/guitar/acoustic/dreadnought/body/gcode"
SQUARE = [(0.0, 0.0), (100.0, 0.0), (100.0, 100.0), (0.0, 100.0)]
WORD = re.compile(r"([XYZ])(-?\d+(?:\.\d+)?)")


def _raises(count: int, width: float) -> None:
    with pytest.raises(HoldingTabLayoutError):
        plan_holding_spans(SQUARE, count, width)


def test_zero_and_negative_counts_do_not_become_a_program() -> None:
    for count in (0, -1, -4):
        with pytest.raises(HoldingTabLayoutError, match="zero is not a no-tabs mode"):
            plan_holding_spans(SQUARE, count, 15.0)


def test_non_positive_width_is_refused() -> None:
    for width in (0, -1.0, -15.0, float("nan"), float("inf")):
        with pytest.raises(HoldingTabLayoutError, match="positive length"):
            plan_holding_spans(SQUARE, 4, width)


def test_width_at_the_spacing_is_refused_and_just_under_stays_off_station_zero() -> None:
    # 400 mm square, 4 tabs: spacing is 100 mm. Equality meets the next tab
    # and puts the first span on station zero. Just under does neither.
    _raises(4, 100.0)
    _raises(4, 100.0 + 1e-4)
    perimeter, spans = plan_holding_spans(SQUARE, 4, 99.95)
    assert len(spans) == 4
    assert all(span.start_mm > 1e-4 and span.end_mm < perimeter - 1e-4 for span in spans)
    assert plunge_z_for_tab(-10.0, -7.0, spans) == -10.0
    lines = ["G1 Z-10.000 F500"]
    lifts = append_holding_pass(
        lines, SQUARE, spans, cut_z=-10.0, tab_z=-7.0, feed_xy=1500.0, feed_z=500.0,
    )
    assert lifts == 4
    assert lines.count("G1 Z-7.000 F500") == 4
    assert _span_lengths(lines, -7.0) == pytest.approx([99.95] * 4, abs=0.02)


def test_a_width_covering_the_path_is_refused() -> None:
    _raises(1, 400.0)
    _raises(1, 500.0)
    _raises(4, 400.0)
    perimeter, spans = plan_holding_spans(SQUARE, 1, 399.9)
    assert len(spans) == 1
    assert spans[0].start_mm > 0.0
    assert spans[0].end_mm < perimeter


def test_generator_refuses_before_writing_a_program() -> None:
    generator = AcousticBodyGenerator.from_style("dreadnought", spindle_rpm=12000)
    refused = (
        {"tab_count": 0},
        {"tab_count": -2},
        {"tab_width_mm": 0},
        {"tab_width_mm": -5},
        {"tab_count": 8, "tab_width_mm": 10000},
    )
    for extra in refused:
        with pytest.raises(HoldingTabLayoutError):
            generator.generate_perimeter_gcode(cut_direction="climb", **extra)


def test_generator_emits_just_under_spacing_and_refuses_the_boundary() -> None:
    generator = AcousticBodyGenerator.from_style("dreadnought", spindle_rpm=12000)
    outline = generator._emission_outline()
    path = orient_cut_travel(
        generator._offset_path(outline.points, 3.175), "climb", inside=False,
    )
    perimeter, _spans = plan_holding_spans(path, 4, 15.0)
    spacing = perimeter / 4
    with pytest.raises(HoldingTabLayoutError, match="meets or overlaps"):
        generator.generate_perimeter_gcode(
            cut_direction="climb", tab_count=4, tab_width_mm=spacing,
        )
    program = generator.generate_perimeter_gcode(
        cut_direction="climb",
        total_depth_mm=10.0,
        stepdown_mm=4.0,
        tab_count=4,
        tab_width_mm=spacing - 0.2,
        tab_height_mm=3.0,
    )
    assert "( Tabs: 4 x " in program
    last = _passes(program)[-1]
    assert last.count("G1 Z-7.000 F500") == 4


def test_emitter_does_not_command_a_tab_below_the_pass() -> None:
    _perimeter, spans = plan_holding_spans(SQUARE, 4, 15.0)
    lines: list[str] = []
    lifts = append_holding_pass(
        lines, SQUARE, spans, cut_z=-9.0, tab_z=-10.0, feed_xy=1500.0, feed_z=500.0,
    )
    assert lifts == 0
    assert not any("Z" in line for line in lines)
    assert any(line.startswith("G1 X") for line in lines)
    assert plunge_z_for_tab(-9.0, -10.0, spans) == -9.0


@pytest.mark.parametrize(
    ("height", "plane"),
    [(2.0, -10.0), (3.0, -9.0)],
)
def test_penultimate_pass_never_moves_down_onto_the_tab_plane(height: float, plane: float) -> None:
    # 12 mm at 3 mm stepdown cuts at -3, -6, -9, -12. The tab plane is
    # final depth plus the height: -10 for 2 mm, -9 for 3 mm.
    generator = AcousticBodyGenerator.from_style("dreadnought", spindle_rpm=12000)
    program = generator.generate_perimeter_gcode(
        tool_diameter_mm=6.35,
        total_depth_mm=12.0,
        stepdown_mm=3.0,
        tab_count=4,
        tab_width_mm=15.0,
        tab_height_mm=height,
        cut_direction="climb",
    )
    passes = _passes(program)
    assert passes[-2][0].endswith("Z = -9.000 )")
    _assert_no_deeper_than(passes[-2], -9.0)
    if plane < -9.0:
        assert f"Z{plane:.3f}" not in "\n".join(passes[-2])
    final = passes[-1]
    assert "Z = -12.000" in final[0]
    _assert_no_deeper_than(final, -12.0)
    assert final.count(f"G1 Z{plane:.3f} F500") == 4
    assert _span_lengths(final, plane) == pytest.approx([15.0] * 4, abs=0.05)


@pytest.fixture
def readiness_lifted(monkeypatch):
    module = importlib.import_module("app.routers.cam.guitar.acoustic_cam_router")
    monkeypatch.setattr(module, "_readiness_gate", lambda route_key: None)


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("tab_count", 0, "greater than or equal to 1"),
        ("tab_count", -3, "greater than or equal to 1"),
        ("tab_width_mm", 0, "greater than 0"),
        ("tab_width_mm", -5, "greater than 0"),
    ],
)
def test_request_boundary_rejects_invalid_count_and_width(client, field, value, message):
    response = client.post(
        BODY,
        params={"download": "false"},
        json={"cut_direction": "climb", "machine": {"spindle_rpm": 12000}, field: value},
    )
    assert response.status_code == 422, response.text
    assert message in response.text
    assert "gcode" not in response.json()


def test_request_boundary_rejects_an_overlapping_layout(client, readiness_lifted):
    response = client.post(
        BODY,
        params={"download": "false"},
        json={
            "cut_direction": "climb",
            "machine": {"spindle_rpm": 12000},
            "tab_count": 4,
            "tab_width_mm": 10000,
        },
    )
    assert response.status_code == 422, response.text
    assert response.json()["detail"]["code"] == "HOLDING_TAB_LAYOUT"
    assert "gcode" not in response.json()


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
    return [chunk for chunk in chunks if chunk and chunk[0].startswith("( Pass ")]


def _assert_no_deeper_than(lines: list[str], cut_z: float) -> None:
    for line in lines:
        words = _motion_words(line)
        if words and "Z" in words:
            assert words["Z"] >= cut_z - 1e-9


def _motion_words(line: str) -> dict[str, float] | None:
    if line.startswith("G0") or line.startswith("G1"):
        return {axis: float(value) for axis, value in WORD.findall(line)}
    return None


def _on_plane(level: float | None, tab_z: float) -> bool:
    return level is not None and abs(level - tab_z) <= 5e-4


def _span_lengths(lines: list[str], tab_z: float) -> list[float]:
    """Path length of each run of XY travel already at ``tab_z``."""
    state = {"x": None, "y": None, "z": None, "running": 0.0, "active": False}
    lengths: list[float] = []
    for line in lines:
        words = _motion_words(line)
        if words is not None:
            _take_motion(state, lengths, line, words, tab_z)
    if state["active"]:
        lengths.append(state["running"])
    return lengths


def _take_motion(state: dict, lengths: list[float], line: str, words: dict, tab_z: float) -> None:
    next_x = words.get("X", state["x"])
    next_y = words.get("Y", state["y"])
    next_z = words.get("Z", state["z"])
    if _moving_on_plane(state, line, words, next_z, tab_z):
        if not state["active"]:
            state["active"] = True
            state["running"] = 0.0
        state["running"] += math.hypot(next_x - state["x"], next_y - state["y"])
    elif state["active"]:
        lengths.append(state["running"])
        state["active"] = False
    state["x"], state["y"], state["z"] = next_x, next_y, next_z


def _moving_on_plane(state: dict, line: str, words: dict, next_z: float | None, tab_z: float) -> bool:
    if state["x"] is None or state["y"] is None:
        return False
    moved = ("X" in words or "Y" in words) and line.startswith("G1")
    return bool(moved and _on_plane(state["z"], tab_z) and _on_plane(next_z, tab_z))
