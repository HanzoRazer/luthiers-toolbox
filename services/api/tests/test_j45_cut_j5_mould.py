"""WO-J45-CUT-J5: one J-45 mould half, from the v5 cavity, with fixed tabs.

Section B of J45_mould_and_tab_test_data.json (sha256_16 01af83069dc1048c).
The part is 262.650 x 731.175 mm. The tool-centre path is 2069.568 mm.
Job inputs have no defaults. A tab centre is finite, on the tool path, and
its span stays off the cavity and off the next span. Evidence stays unadmitted.
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import replace
from pathlib import Path

import pytest

from app.cam.generator_readiness import GENERATOR_READINESS, GeneratorReadiness
from app.cam.planner_input_error import PlannerInputError
from app.generators.acoustic_body_generator import AcousticBodyGenerator
from app.generators.acoustic_holding_tabs import closed_segments, plan_holding_spans, point_at
from app.generators.acoustic_j45_mould import generate_mould_half_gcode
from app.instrument_geometry.body.j45_mould import (
    HOLE_DIAMETER_MM,
    build_half,
    lies_on_cavity,
    project_station,
)
from app.instrument_geometry.body.j45_output import EMITTABLE_J45_EVIDENCE
from app.instrument_geometry.body.j45_v5 import mold_cavity_reference, resolve_brunel_v5
from app.instrument_geometry.datum import DatumContractError

FIXTURE = Path(__file__).parent / "cam" / "fixtures" / "acoustic" / "j45_mould_half_section_b.json"
PART_WIDTH_MM = 262.650
PART_LENGTH_MM = 731.175
TOOL_PATH_MM = 2069.568
TOOL_MM = 6.35
# Chorded arcs and round joins. Observed on this tree: path 2069.541, stations 0.021.
PATH_TOLERANCE_MM = 0.05
STATION_TOLERANCE_MM = 0.05
HOLE_TOLERANCE_MM = 0.1
PROFILE = "GRBL_3018_Default"
PROCESSORS = (
    Path(__file__).resolve().parents[1]
    / "app" / "data_registry" / "edition" / "pro" / "posts" / "processors.json"
)
# Shop setup the program states and does not choose. Test values only.
SETUP = {
    "peck_mm": 5.0,
    "feed_xy_mm_min": 2500.0,
    "plunge_mm_min": 300.0,
    "stepdown_mm": 4.9,
    "tab_width_mm": 8.0,
}
SETUP_FIELDS = tuple(SETUP)
_G8X = re.compile(r"\bG8\d\b")


def _section() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))["B_mould_half"]


def _program(**overrides) -> str:
    job = {
        "half": "bass",
        "stock_thickness_mm": 19.05,
        "tool_diameter_mm": TOOL_MM,
        "spindle_rpm": 12000,
        "cut_direction": "conventional",
        "acceptance_tolerance_mm": 0.25,
        **SETUP,
    }
    job.update(overrides)
    return generate_mould_half_gcode(**job)


def _bass_path():
    from app.generators.acoustic_cut_direction import orient_cut_travel
    from app.instrument_geometry.body.j45_mould import neck_joint_start, start_at, tool_centre_ring

    half = build_half(resolve_brunel_v5(), "bass")
    ring = start_at(tool_centre_ring(half.part, TOOL_MM / 2.0), neck_joint_start("bass", TOOL_MM / 2.0))
    return half, orient_cut_travel(ring, "conventional", inside=False, keep_start=True)


def test_section_b_names_its_source() -> None:
    record = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert record["original_json_sha256_16"] == "01af83069dc1048c"
    assert record["source_commit"] == "3b52fbce5153c644390719075e4e5e87a405f1ae"
    section = record["B_mould_half"]
    assert section["part_mm"]["band_wall"] == 60.0
    assert section["part_mm"]["ear"] == {"out_from_joint": 50.0, "past_body_end": 110.0}
    assert len(section["holes"]) == 14
    assert len(section["expected_tabs_fixed_plan"]) == 6


def test_bass_half_matches_the_fixture_part_and_path() -> None:
    half, path = _bass_path()
    _segments, length = closed_segments(path)
    assert half.width_mm == pytest.approx(PART_WIDTH_MM, abs=0.02)
    assert half.width_mm == pytest.approx(_section()["part_mm"]["bbox"][0], abs=0.02)
    assert half.length_mm == pytest.approx(PART_LENGTH_MM, abs=1e-6)
    assert length == pytest.approx(TOOL_PATH_MM, abs=PATH_TOLERANCE_MM)
    assert length == pytest.approx(_section()["tool_centre_path"]["length_mm"], abs=PATH_TOLERANCE_MM)
    assert path[0] == pytest.approx((-TOOL_MM / 2.0, -55.0), abs=1e-6)
    assert half.cavity[0] == pytest.approx((0.0, 0.0), abs=1e-6)
    assert half.cavity[-1] == pytest.approx((0.0, 511.175), abs=1e-6)


def test_fixed_tabs_match_the_fixture_and_stay_off_the_cavity() -> None:
    half, path = _bass_path()
    for tab in _section()["expected_tabs_fixed_plan"]:
        station, centre = project_station(path, tuple(tab["tool_centre_xy"]))
        assert station == pytest.approx(tab["station_mm"], abs=STATION_TOLERANCE_MM)
        assert centre == pytest.approx(tuple(tab["tool_centre_xy"]), abs=STATION_TOLERANCE_MM)
        assert lies_on_cavity(centre, half.cavity) is False
        assert tab["clear_of_cavity_edge_mm"] >= 55.0


def test_even_spacing_puts_two_tabs_on_the_cavity_edge() -> None:
    half, path = _bass_path()
    _perimeter, spans = plan_holding_spans(path, 6, 8.0)
    segments, perimeter = closed_segments(path)
    hits = []
    for index, span in enumerate(spans):
        centre = point_at(segments, perimeter, (span.start_mm + span.end_mm) / 2.0)
        hits.append(lies_on_cavity(centre, half.cavity))
        recorded = _section()["even_spacing_would_give"][index]
        assert lies_on_cavity(tuple(recorded["centre_xy"]), half.cavity) is recorded["on_cavity_edge"]
    assert hits.count(True) == 2


def test_a_non_finite_tab_centre_is_refused_before_geometry(monkeypatch) -> None:
    def _geometry(*_args, **_kwargs):
        raise AssertionError("geometry ran")

    monkeypatch.setattr("app.generators.acoustic_j45_mould.build_half", _geometry)
    with pytest.raises(PlannerInputError, match="finite"):
        _program(tab_centres=[(float("nan"), 0.0)])


def test_a_tab_centre_off_the_tool_path_is_refused() -> None:
    with pytest.raises(PlannerInputError, match="tool-centre path"):
        _program(tab_centres=[(5000.0, 5000.0)])


def test_a_duplicate_tab_centre_is_refused() -> None:
    _half, path = _bass_path()
    segments, perimeter = closed_segments(path)
    centre = point_at(segments, perimeter, 20.0)
    with pytest.raises(PlannerInputError, match="overlap"):
        _program(tab_centres=[centre, centre])


def test_tab_centres_two_millimetres_apart_are_refused() -> None:
    _half, path = _bass_path()
    segments, perimeter = closed_segments(path)
    first = point_at(segments, perimeter, 20.0)
    second = point_at(segments, perimeter, 22.0)
    with pytest.raises(PlannerInputError, match="overlap"):
        _program(tab_centres=[first, second])


# Ends and the mid-length point sit 35 mm or more off x = 0. The vertex
# between the start and the centre sits 25 mm off, inside the 30 mm keep-out.
_BOWED_SPAN = ((40.0, 0.0), (25.0, 25.0), (40.0, 50.0), (40.0, 100.0))
_BOWED_CAVITY = ((0.0, 0.0), (0.0, 100.0))


def _mid_length(span: tuple[tuple[float, float], ...]) -> tuple[float, float]:
    lengths = [
        math.hypot(end[0] - start[0], end[1] - start[1])
        for start, end in zip(span, span[1:])
    ]
    target = sum(lengths) / 2.0
    walked = 0.0
    for (start, end), length in zip(zip(span, span[1:]), lengths):
        if walked + length >= target:
            ratio = (target - walked) / length
            return (
                start[0] + ratio * (end[0] - start[0]),
                start[1] + ratio * (end[1] - start[1]),
            )
        walked += length
    return span[-1]


def test_a_span_that_bows_into_the_keep_out_is_refused(monkeypatch) -> None:
    centre = _mid_length(_BOWED_SPAN)
    assert lies_on_cavity(_BOWED_SPAN[0], _BOWED_CAVITY) is False
    assert lies_on_cavity(_BOWED_SPAN[-1], _BOWED_CAVITY) is False
    assert lies_on_cavity(centre, _BOWED_CAVITY) is False
    assert lies_on_cavity(_BOWED_SPAN[1], _BOWED_CAVITY) is True

    def _bowed(*_args, **_kwargs):
        return list(_BOWED_SPAN)

    def _cavity(resolved, side):
        return replace(build_half(resolved, side), cavity=_BOWED_CAVITY)

    monkeypatch.setattr("app.generators.acoustic_j45_mould.polyline_between", _bowed)
    monkeypatch.setattr("app.generators.acoustic_j45_mould.build_half", _cavity)
    with pytest.raises(DatumContractError) as caught:
        _program(tab_centres=[(-TOOL_MM / 2.0, -55.0)])
    assert caught.value.code == "cavity_tab"


def test_a_tab_on_the_cavity_edge_is_refused_before_a_program() -> None:
    _half, path = _bass_path()
    segments, perimeter = closed_segments(path)
    _length, spans = plan_holding_spans(path, 6, 8.0)
    centres = [
        point_at(segments, perimeter, (span.start_mm + span.end_mm) / 2.0)
        for span in spans
    ]
    with pytest.raises(DatumContractError) as caught:
        _program(tab_centres=centres)
    assert caught.value.code == "cavity_tab"


def test_registration_holes_and_joint_pins_match_the_fixture() -> None:
    half = build_half(resolve_brunel_v5(), "bass")
    assert len(half.holes) == 14
    assert all(hole["dia_mm"] == HOLE_DIAMETER_MM for hole in _section()["holes"])
    for recorded in _section()["holes"]:
        nearest = min(
            math.hypot(recorded["xy"][0] - point[0], recorded["xy"][1] - point[1])
            for point in half.holes
        )
        assert nearest <= HOLE_TOLERANCE_MM
    assert half.holes[-2] == pytest.approx((0.0, -30.0))
    assert half.holes[-1] == pytest.approx((0.0, 541.175))


def test_treble_is_the_other_half() -> None:
    treble = build_half(resolve_brunel_v5(), "treble")
    assert treble.width_mm == pytest.approx(PART_WIDTH_MM, abs=0.02)
    assert treble.length_mm == pytest.approx(PART_LENGTH_MM, abs=1e-6)
    assert max(point[0] for point in treble.part) == pytest.approx(0.0, abs=1e-6)
    assert min(point[0] for point in treble.part) < -200.0
    assert len(treble.holes) == 14
    program = _program(half="treble")
    assert "( Half: treble )" in program
    assert "G0 X3.175 Y-55.000" in program


def test_the_program_states_the_job_and_cuts_holes_before_the_contour() -> None:
    program = _program()
    assert "( Origin: v5 frame, neck-end centerline, +X bass, +Y neck to tail, mm )" in program
    assert "( Half: bass )" in program
    assert "( Stock thickness: 19.050 mm, measured )" in program
    assert "( Tool diameter: 6.350 mm )" in program
    assert "( Spindle: 12000 rpm )" in program
    assert "( Cut direction: conventional )" in program
    assert "( Acceptance tolerance: +/- 0.250 mm; evidence not admitted )" in program
    assert "( Breakthrough: 0.500 mm; Z0 top of stock; final Z -19.550 )" in program
    assert program.index("( Operation 1: peck drill 14 holes )") < program.index("( Operation 2: outside contour )")
    assert "M3 S12000" in program
    assert "G0 X-3.175 Y-55.000" in program


def test_the_header_states_the_setup() -> None:
    program = _program()
    assert "( Holes: 14 x 6.35 mm, peck 5.000 mm as G0/G1, no canned cycle; " in program
    assert "( Contour: outside, closed, 4 passes, stepdown 4.900 mm )" in program
    assert "( Tabs: 6 x 8.000 mm bridge + 6.350 mm tool, 3.0 mm tall; none on the cavity edge )" in program
    assert "( Feeds: XY 2500 mm/min, plunge 300 mm/min )" in program


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("half", None),
        ("stock_thickness_mm", None),
        ("tool_diameter_mm", None),
        ("spindle_rpm", None),
        ("cut_direction", None),
        ("acceptance_tolerance_mm", None),
        *((field, None) for field in SETUP_FIELDS),
    ],
)
def test_a_missing_job_input_is_refused(field, value) -> None:
    with pytest.raises((PlannerInputError, DatumContractError)):
        _program(**{field: value})


@pytest.mark.parametrize(
    "value",
    [0, -1, float("nan"), float("inf"), True, "19"],
)
def test_a_non_positive_stock_thickness_is_refused(value) -> None:
    with pytest.raises(PlannerInputError, match="stock_thickness_mm"):
        _program(stock_thickness_mm=value)


def test_spindle_uses_the_j3_refusal() -> None:
    with pytest.raises(PlannerInputError, match="must be > 0"):
        _program(spindle_rpm=0)
    with pytest.raises(PlannerInputError, match="must be an integer"):
        _program(spindle_rpm=12000.4)
    with pytest.raises(PlannerInputError, match=r"spindle.max_rpm 12000"):
        _program(spindle_rpm=12001, machine_profile_id=PROFILE)


def test_manual_cut_direction_is_refused() -> None:
    with pytest.raises(DatumContractError) as caught:
        _program(cut_direction="manual")
    assert caught.value.code == "cut_direction"


def test_the_program_does_not_admit_evidence() -> None:
    _program()
    cavity = mold_cavity_reference(resolve_brunel_v5())
    assert cavity["admits_evidence"] is None
    assert cavity["acceptance_tolerance_mm"] is None
    assert cavity["consumer"] is None
    assert EMITTABLE_J45_EVIDENCE == frozenset()
    assert GENERATOR_READINESS["acoustic_body"].readiness is GeneratorReadiness.BLOCKED
    generator = AcousticBodyGenerator.from_style(
        "j45", resolved_j45=resolve_brunel_v5(), spindle_rpm=12000,
    )
    with pytest.raises(DatumContractError) as caught:
        generator.generate_perimeter_gcode(cut_direction="climb")
    assert caught.value.code == "provisional_evidence"


def _code(program: str) -> str:
    """The program without its ( ... ) comments."""
    return re.sub(r"\([^)]*\)", "", program)


def test_grbl_and_ddcsv_list_no_canned_cycles() -> None:
    processors = json.loads(PROCESSORS.read_text(encoding="utf-8"))["processors"]
    assert processors["grbl"]["capabilities"]["canned_cycles"] is False
    assert processors["ddcsv"]["capabilities"]["canned_cycles"] is False


@pytest.mark.parametrize("half", ["bass", "treble"])
def test_the_program_has_no_canned_cycle_word(half) -> None:
    program = _program(half=half)
    assert _G8X.search(_code(program)) is None
    assert _G8X.search(program) is None


def test_each_hole_is_pecked_with_explicit_moves() -> None:
    program = _program()
    drilling = program[program.index("( Operation 1"):program.index("( Operation 2")]
    holes = drilling.split("G0 Z10.000\n")[1:]
    assert len(holes) == 14
    for hole in holes:
        moves = [line for line in hole.splitlines() if line.startswith(("G0", "G1"))]
        assert moves[0].startswith("G0 X")
        assert moves[1:] == [
            "G0 Z3.000", "G1 Z-5.000 F300",
            "G0 Z3.000", "G1 Z-10.000 F300",
            "G0 Z3.000", "G1 Z-15.000 F300",
            "G0 Z3.000", "G1 Z-19.550 F300",
            "G0 Z3.000",
        ]


@pytest.mark.parametrize("diameter", [3.175, 12.7])
def test_a_tool_other_than_the_hole_diameter_is_refused_before_a_move(monkeypatch, diameter) -> None:
    def _geometry(*_args, **_kwargs):
        raise AssertionError("geometry ran")

    monkeypatch.setattr("app.generators.acoustic_j45_mould.build_half", _geometry)
    with pytest.raises(PlannerInputError, match=r"tool_diameter_mm must be 6\.35 mm"):
        _program(tool_diameter_mm=diameter)
    assert HOLE_DIAMETER_MM == TOOL_MM


@pytest.mark.parametrize("field", SETUP_FIELDS)
@pytest.mark.parametrize("value", [None, 0, -1.0, float("nan"), float("inf"), True, "5"])
def test_shop_setup_is_required_finite_and_positive(monkeypatch, field, value) -> None:
    def _geometry(*_args, **_kwargs):
        raise AssertionError("geometry ran")

    monkeypatch.setattr("app.generators.acoustic_j45_mould.build_half", _geometry)
    with pytest.raises(PlannerInputError, match=f"{field} is required"):
        _program(**{field: value})


def test_the_header_repeats_the_supplied_setup() -> None:
    program = _program(
        peck_mm=3.0, feed_xy_mm_min=1800.0, plunge_mm_min=250.0,
        stepdown_mm=3.5, tab_width_mm=10.0,
    )
    assert "peck 3.000 mm as G0/G1" in program
    assert "( Contour: outside, closed, 6 passes, stepdown 3.500 mm )" in program
    assert "( Tabs: 6 x 10.000 mm bridge + 6.350 mm tool," in program
    assert "( Feeds: XY 1800 mm/min, plunge 250 mm/min )" in program
    assert "G1 Z-3.000 F250" in program
    assert "F2500" not in program and "F300" not in program


def test_every_pass_below_the_tab_top_keeps_the_tabs() -> None:
    # Final Z -19.550, tab top -16.550. A 1 mm stepdown puts four passes below it.
    program = _program(stepdown_mm=1.0)
    contour = program[program.index("( Operation 2"):]
    passes = contour.split("( Pass ")[1:]
    assert len(passes) == 20
    below = [block for block in passes if float(block.split("Z = ")[1].split(" ")[0]) < -16.55]
    assert len(below) == 4
    for block in below:
        assert "G1 Z-16.550 F300" in block
