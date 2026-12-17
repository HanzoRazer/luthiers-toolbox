"""Regression checks for the PR #506 review findings.

1. Direct generator calls must not emit G-code from a synthetic or provisional J-45.
2. The scoped preview must carry finished arcs, not only segment start points.
3. A frame id reused with other units, origin, or axes is a different frame.

Expected values are computed here from closed-form geometry, not read back
from the implementation.
"""

from __future__ import annotations

import math
import pytest

from app.generators.acoustic_body_generator import AcousticBodyGenerator
from app.instrument_geometry.body.j45_datum import (
    ArcVertex,
    Calibration,
    J45PerimeterSource,
    J45SoundholeSource,
    resolve_j45,
)
from app.instrument_geometry.body.j45_output import (
    PREVIEW_CHORD_ERROR_MM,
    offset_circle,
    offset_line_point,
)
from app.instrument_geometry.datum import (
    DatumContractError,
    EvidenceClass,
    FeatureRole,
    Frame,
    LinearUnits,
    compose,
    identity,
    translation,
)


GCODE_METHODS = (
    "generate_perimeter_gcode",
    "generate_soundhole_gcode",
    "generate_binding_channel_gcode",
)
# Rectangle 20 x 10 whose closing edge (0,10) -> (0,0) is a CCW quarter arc.
# Arc center (5, 5), radius 5*sqrt(2): it bulges to x = 5 - 5*sqrt(2), past both endpoints.
QUARTER = math.tan(math.pi / 8.0)
ARC_VERTICES = (
    ArcVertex(0.0, 0.0, 0.0),
    ArcVertex(20.0, 0.0, 0.0),
    ArcVertex(20.0, 10.0, 0.0),
    ArcVertex(0.0, 10.0, QUARTER),
)
ARC_CENTER = (5.0, 5.0)
ARC_RADIUS = 5.0 * math.sqrt(2.0)


def _frame(frame_id: str = "design", **overrides: object) -> Frame:
    values: dict[str, object] = {
        "frame_id": frame_id,
        "units": LinearUnits.MILLIMETRE,
        "origin_name": "neck_end_centerline",
        "x_axis": "+X",
        "y_axis": "+Y_tail",
    }
    values.update(overrides)
    return Frame(**values)  # type: ignore[arg-type]


def _perimeter(vertices: tuple[ArcVertex, ...] = ARC_VERTICES, **overrides: object) -> J45PerimeterSource:
    values: dict[str, object] = {
        "variant": "j45", "revision": "synthetic-1", "locator": "tests", "frame": _frame(),
        "role": FeatureRole.FINISHED_OUTSIDE, "evidence_class": EvidenceClass.SYNTHETIC,
        "vertices": vertices, "authority_id": "synthetic-fixture", "calibration": Calibration("cal-1"),
    }
    values.update(overrides)
    return J45PerimeterSource(**values)  # type: ignore[arg-type]


def _soundhole(**overrides: object) -> J45SoundholeSource:
    values: dict[str, object] = {
        "variant": "j45", "revision": "synthetic-1", "locator": "tests", "frame": _frame(),
        "role": FeatureRole.SOUNDHOLE, "evidence_class": EvidenceClass.SYNTHETIC,
        "center_x": 12.0, "center_y": 5.0, "diameter": 4.0,
        "authority_id": "synthetic-fixture", "calibration": Calibration("cal-1"),
    }
    values.update(overrides)
    return J45SoundholeSource(**values)  # type: ignore[arg-type]


def _resolved():
    body = _perimeter()
    return resolve_j45(body, _soundhole(), (identity(body.frame, "stay"),))


# --- 1. G-code emission boundary -------------------------------------------


def _legal_call(generator, method: str):
    """A complete request. The remaining refusal is the evidence gate."""
    kwargs = {} if method == "generate_soundhole_gcode" else {"cut_direction": "climb"}
    return getattr(generator, method)(**kwargs)


@pytest.mark.parametrize("method", GCODE_METHODS)
def test_synthetic_scoped_j45_refuses_direct_gcode(method: str) -> None:
    generator = AcousticBodyGenerator.from_style(
        "j45", resolved_j45=_resolved(), spindle_rpm=12000,
    )
    with pytest.raises(DatumContractError) as refused:
        _legal_call(generator, method)
    assert refused.value.code == "provisional_evidence"


@pytest.mark.parametrize("method", GCODE_METHODS)
def test_legacy_provisional_j45_refuses_direct_gcode(method: str) -> None:
    generator = AcousticBodyGenerator.from_style("j45", spindle_rpm=12000)
    with pytest.raises(DatumContractError) as refused:
        _legal_call(generator, method)
    assert refused.value.code == "provisional_evidence"


def test_refused_j45_keeps_its_preview_with_evidence_status() -> None:
    scoped = AcousticBodyGenerator.from_style("j45", resolved_j45=_resolved()).generate_outline()
    assert (scoped.provisional, scoped.evidence_class) == (True, "synthetic")
    legacy = AcousticBodyGenerator.from_style("j45").generate_outline()
    assert (legacy.provisional, legacy.evidence_class) == (True, "provisional")
    assert legacy.point_count == 30


def test_scoped_synthetic_status_reaches_dict_and_svg() -> None:
    result = AcousticBodyGenerator.from_style("j45", resolved_j45=_resolved()).generate_outline()
    assert result.to_dict()["evidence_class"] == "synthetic"
    assert 'data-evidence="synthetic"' in result.to_svg()


@pytest.mark.parametrize(("style", "evidence"), [("j45", "provisional"), ("dreadnought", None)])
def test_preview_route_reports_evidence_class(client, style: str, evidence) -> None:
    response = client.post("/api/cam/guitar/acoustic/preview", json={"style": style, "scale": 1.0})
    assert response.status_code == 200, response.text
    assert response.json()["evidence_class"] == evidence


@pytest.mark.parametrize("method", GCODE_METHODS)
def test_gate_is_scoped_to_j45_and_dreadnought_still_emits(method: str) -> None:
    """Control: the gate must not be a blanket refusal."""
    kwargs = {} if method == "generate_soundhole_gcode" else {"cut_direction": "climb"}
    generator = AcousticBodyGenerator.from_style("dreadnought", spindle_rpm=12000)
    gcode = getattr(generator, method)(**kwargs)
    assert any(line.startswith("G1") for line in gcode.splitlines())


# --- 2. Arcs reach the preview ----------------------------------------------


def test_preview_bounds_include_an_arc_extremum_beyond_its_endpoints() -> None:
    result = AcousticBodyGenerator.from_style("j45", resolved_j45=_resolved()).generate_outline()
    expected_min_x = ARC_CENTER[0] - ARC_RADIUS  # about -2.071, left of both endpoints at x = 0
    assert result.bounding_box["min_x"] == pytest.approx(expected_min_x)
    assert result.bounding_box["max_x"] == pytest.approx(20.0)
    assert result.width_mm == pytest.approx(20.0 - expected_min_x)
    assert result.length_mm == pytest.approx(10.0)
    assert result.point_count > len(ARC_VERTICES)


def test_preview_samples_lie_on_the_arc_within_the_chord_error() -> None:
    result = AcousticBodyGenerator.from_style("j45", resolved_j45=_resolved()).generate_outline()
    on_arc = [p for p in result.points if p[0] <= 0.0 and p != (0.0, 0.0)]
    assert len(on_arc) >= 3
    for point in on_arc:
        assert math.hypot(point[0] - ARC_CENTER[0], point[1] - ARC_CENTER[1]) == pytest.approx(ARC_RADIUS)
    ordered = [(0.0, 10.0)] + [p for p in on_arc if p != (0.0, 10.0)] + [(0.0, 0.0)]
    for start, end in zip(ordered, ordered[1:]):
        half_chord = math.hypot(end[0] - start[0], end[1] - start[1]) / 2.0
        sagitta = ARC_RADIUS - math.sqrt(ARC_RADIUS ** 2 - half_chord ** 2)
        assert sagitta <= PREVIEW_CHORD_ERROR_MM + 1e-12


def test_preview_centroid_is_the_area_centroid() -> None:
    result = AcousticBodyGenerator.from_style("j45", resolved_j45=_resolved()).generate_outline()
    theta = math.pi / 2.0
    segment_area = 0.5 * ARC_RADIUS ** 2 * (theta - math.sin(theta))
    segment_offset = 4.0 * ARC_RADIUS * math.sin(theta / 2.0) ** 3 / (3.0 * (theta - math.sin(theta)))
    segment_x = ARC_CENTER[0] - segment_offset
    expected_x = (200.0 * 10.0 + segment_area * segment_x) / (200.0 + segment_area)
    assert result.centroid[0] == pytest.approx(expected_x, abs=PREVIEW_CHORD_ERROR_MM)
    assert result.centroid[1] == pytest.approx(5.0, abs=1e-6)
    assert any("area centroid" in note for note in result.notes)


# --- 3. Frame metadata, not frame id ----------------------------------------


CONFLICTS = [
    {"units": LinearUnits.INCH},
    {"origin_name": "tail_block_centerline"},
    {"x_axis": "-X"},
    {"y_axis": "+Y"},
]


@pytest.mark.parametrize("conflict", CONFLICTS)
def test_soundhole_frame_with_reused_id_and_other_metadata_is_rejected(conflict: dict) -> None:
    body = _perimeter()
    with pytest.raises(DatumContractError) as caught:
        resolve_j45(body, _soundhole(frame=_frame(**conflict)), (identity(body.frame, "stay"),))
    assert caught.value.code == "bad_frame"


@pytest.mark.parametrize("conflict", CONFLICTS)
def test_chain_source_with_reused_id_and_other_metadata_is_rejected(conflict: dict) -> None:
    hop_source = _frame(**conflict)
    destination = _frame("out", units=hop_source.units)
    with pytest.raises(DatumContractError) as caught:
        resolve_j45(_perimeter(), _soundhole(), (translation(hop_source, destination, 0.0, 0.0, "hop"),))
    assert caught.value.code == "bad_frame"


@pytest.mark.parametrize("conflict", CONFLICTS[1:])
def test_chain_hops_sharing_an_id_with_other_metadata_are_rejected(conflict: dict) -> None:
    first = translation(_frame("a"), _frame("b"), 1.0, 0.0, "first")
    second = translation(_frame("b", **conflict), _frame("c"), 0.0, 1.0, "second")
    with pytest.raises(DatumContractError) as caught:
        compose((first, second), "conflicted")
    assert caught.value.code == "bad_frame"


def test_matching_frames_still_resolve() -> None:
    source = _frame("fixture")
    moved = resolve_j45(
        _perimeter(frame=source), _soundhole(frame=source),
        (translation(source, _frame(), 7.0, 11.0, "move"),),
    )
    assert moved.soundhole.center == pytest.approx((19.0, 16.0))


# --- offset helpers ---------------------------------------------------------


@pytest.mark.parametrize(
    "args",
    [
        ((0.0, 0.0), math.inf, 1.0),
        ((0.0, 0.0), math.nan, 1.0),
        ((math.nan, 0.0), 10.0, 1.0),
        ((0.0, math.inf), 10.0, 1.0),
        ((0.0, 0.0), 10.0, math.nan),
        ((0.0, 0.0), 1e308, 1e308),  # finite inputs, overflowing result
    ],
)
def test_offset_circle_rejects_nonfinite_inputs_and_results(args) -> None:
    center, diameter, distance = args
    with pytest.raises(DatumContractError) as caught:
        offset_circle(center, diameter, distance, "outside")
    assert caught.value.code == "nonfinite"


def test_offset_line_point_rejects_a_nonfinite_point() -> None:
    with pytest.raises(DatumContractError) as caught:
        offset_line_point((0.0, 0.0), (10.0, 0.0), (math.nan, 0.0), 1.0, "outside")
    assert caught.value.code == "nonfinite"


@pytest.mark.parametrize(
    ("args", "detail"),
    [
        # Edge length 2e308 overflows; the old code returned (0.0, nan).
        (((-1e308, 0.0), (1e308, 0.0), (0.0, 0.0), 1.0), "offset line length"),
        # Normal (0, -1) for a +X edge; -1e308 - 1e308 overflows.
        (((0.0, 0.0), (10.0, 0.0), (0.0, -1e308), 1e308), "line offset result"),
    ],
)
def test_offset_line_point_rejects_an_overflowing_result(args, detail: str) -> None:
    start, end, point, distance = args
    with pytest.raises(DatumContractError) as caught:
        offset_line_point(start, end, point, distance, "outside")
    assert caught.value.code == "nonfinite"
    assert detail in str(caught.value)
