"""Synthetic J-45 perimeter and soundhole checks.

The coordinates asserted below are calculated in this file. The stored J-45
outline is not a drawing measurement, and these checks do not rerun the
missing commit's terminal results.
"""

from __future__ import annotations

import math
from dataclasses import replace

import pytest

from app.generators.acoustic_body_generator import AcousticBodyGenerator
from app.instrument_geometry.body.j45_bulge import (
    J45_BODY_OUTLINE,
    J45_BODY_OUTLINE_WITH_BULGE,
    J45_BULGE_SEGMENT,
)
from app.instrument_geometry.body.j45_datum import (
    ArcVertex,
    Calibration,
    J45PerimeterSource,
    J45SoundholeSource,
    profile_measures,
    resolve_j45,
    sample_perimeter,
    station_crossings,
    stored_j45_perimeter_candidate,
)
from app.instrument_geometry.body.j45_output import offset_circle, offset_line_point
from app.instrument_geometry.body.outlines import get_body_outline
from app.instrument_geometry.datum import (
    DatumContractError,
    EvidenceClass,
    FeatureRole,
    Frame,
    LinearUnits,
    identity,
    reflection_x,
    translation,
)


BULGE = math.tan(math.pi / 8.0)
LINE_VERTICES = (
    ArcVertex(0.0, 0.0, 0.0),
    ArcVertex(50.0, 0.0, 0.0),
    ArcVertex(40.0, 30.0, 0.0),
    ArcVertex(-10.0, 20.0, 0.0),
)
ARC_VERTICES = (
    ArcVertex(0.0, 0.0, 0.0),
    ArcVertex(20.0, 0.0, 0.0),
    ArcVertex(20.0, 10.0, 0.0),
    ArcVertex(0.0, 10.0, BULGE),
)


def _frame(frame_id: str = "design") -> Frame:
    return Frame(frame_id, LinearUnits.MILLIMETRE, "neck_end_centerline", "+X", "+Y_tail")


def _perimeter(vertices: tuple[ArcVertex, ...] = LINE_VERTICES, **overrides: object) -> J45PerimeterSource:
    values: dict[str, object] = {
        "variant": "j45",
        "revision": "synthetic-1",
        "locator": "tests/test_ltb_j45_datum.py",
        "frame": _frame(),
        "role": FeatureRole.FINISHED_OUTSIDE,
        "evidence_class": EvidenceClass.SYNTHETIC,
        "vertices": vertices,
        "authority_id": "synthetic-fixture",
        "calibration": Calibration("fixture-cal-1"),
    }
    values.update(overrides)
    return J45PerimeterSource(**values)  # type: ignore[arg-type]


def _soundhole(**overrides: object) -> J45SoundholeSource:
    values: dict[str, object] = {
        "variant": "j45",
        "revision": "synthetic-1",
        "locator": "tests/test_ltb_j45_datum.py",
        "frame": _frame(),
        "role": FeatureRole.SOUNDHOLE,
        "evidence_class": EvidenceClass.SYNTHETIC,
        # Inside both LINE_VERTICES and ARC_VERTICES with clearance: the
        # scoped boundary refuses a soundhole that is not inside the body.
        "center_x": 12.0,
        "center_y": 5.0,
        "diameter": 4.0,
        "authority_id": "synthetic-fixture",
        "calibration": Calibration("fixture-cal-1"),
    }
    values.update(overrides)
    return J45SoundholeSource(**values)  # type: ignore[arg-type]


def _resolve(perimeter: J45PerimeterSource | None = None, soundhole: J45SoundholeSource | None = None):
    body = perimeter if perimeter is not None else _perimeter()
    hole = soundhole if soundhole is not None else _soundhole()
    return resolve_j45(body, hole, (identity(body.frame, "stay"),))


def test_asymmetric_line_profile_selects_the_outside_and_both_crossings() -> None:
    resolved = _resolve()
    measures = profile_measures(resolved.perimeter)
    assert measures["signed_area"] == pytest.approx(1300.0)
    assert measures["width"] == pytest.approx(60.0)
    hits = station_crossings(resolved.perimeter, "x", 20.0)
    assert [(hit.position, hit.travel_sign) for hit in hits] == [
        pytest.approx((0.0, 1)),
        pytest.approx((26.0, -1)),
    ]


def test_closing_arc_keeps_its_sign_and_both_station_crossings() -> None:
    resolved = _resolve(_perimeter(ARC_VERTICES))
    assert resolved.perimeter.segments[-1].bulge == pytest.approx(BULGE)
    measures = profile_measures(resolved.perimeter)
    assert measures["signed_area"] == pytest.approx(200.0 + 25.0 * (math.pi / 2.0 - 1.0))
    assert measures["width"] == pytest.approx(15.0 + 5.0 * math.sqrt(2.0))
    hits = station_crossings(resolved.perimeter, "x", -1.0)
    assert len(hits) == 2
    assert hits[0].position == pytest.approx(5.0 - math.sqrt(14.0))
    assert hits[1].position == pytest.approx(5.0 + math.sqrt(14.0))
    assert hits[0].travel_sign == 1
    assert hits[1].travel_sign == -1


def test_vertex_roll_and_translation_preserve_widths() -> None:
    original = _resolve(_perimeter(ARC_VERTICES))
    rolled_vertices = ARC_VERTICES[1:] + ARC_VERTICES[:1]
    rolled = _resolve(_perimeter(rolled_vertices))
    original_bulges = tuple(segment.bulge for segment in original.perimeter.segments)
    rolled_bulges = tuple(segment.bulge for segment in rolled.perimeter.segments)
    assert rolled_bulges == original_bulges[1:] + original_bulges[:1]
    assert profile_measures(rolled.perimeter)["width"] == pytest.approx(
        profile_measures(original.perimeter)["width"]
    )

    source = _frame("fixture")
    design = _frame("design")
    moved = resolve_j45(
        replace(_perimeter(), frame=source),
        replace(_soundhole(), frame=source),
        (translation(source, design, 7.0, 11.0, "move"),),
    )
    assert moved.perimeter.segments[0].start == pytest.approx((7.0, 11.0))
    assert profile_measures(moved.perimeter)["width"] == pytest.approx(60.0)
    hits = station_crossings(moved.perimeter, "x", 27.0)
    assert [hit.position for hit in hits] == pytest.approx([11.0, 37.0])
    assert [hit.travel_sign for hit in hits] == [1, -1]


def test_chord_error_sampling_stays_on_the_arc() -> None:
    radius = 10.0
    arc = (
        ArcVertex(radius, 0.0, BULGE),
        ArcVertex(0.0, radius, 0.0),
        ArcVertex(0.0, 0.0, 0.0),
    )
    resolved = _resolve(_perimeter(arc), _soundhole(center_x=3.0, center_y=3.0, diameter=2.0))
    assert resolved.perimeter.segments[0].bulge == pytest.approx(BULGE)
    samples = sample_perimeter(resolved.perimeter, 0.01)
    arc_samples = [point for point in samples if math.hypot(point[0], point[1]) == pytest.approx(radius)]
    assert len(arc_samples) > 2
    sweep = math.pi / 2.0
    step = sweep / (len(arc_samples) - 1)
    assert radius * (1.0 - math.cos(step / 2.0)) <= 0.01


def test_offset_direction_and_distance_are_separate() -> None:
    outside = offset_line_point((0.0, 0.0), (10.0, 0.0), (5.0, 0.0), 2.0, "outside")
    inside = offset_line_point((0.0, 0.0), (10.0, 0.0), (5.0, 0.0), 2.0, "inside")
    assert outside == pytest.approx((5.0, -2.0))
    assert inside == pytest.approx((5.0, 2.0))
    assert math.hypot(outside[0] - 5.0, outside[1]) == pytest.approx(2.0)
    grown_center, grown = offset_circle((12.5, 80.0), 90.0, 3.0, "outside")
    shrunk_center, shrunk = offset_circle((12.5, 80.0), 90.0, 3.0, "inside")
    assert grown_center == shrunk_center == (12.5, 80.0)
    assert grown == pytest.approx(96.0)
    assert shrunk == pytest.approx(84.0)


@pytest.mark.parametrize(
    ("perimeter_override", "soundhole_override", "code"),
    [
        ({"role": FeatureRole.INSET}, {}, "inset_substitution"),
        ({"role": FeatureRole.SOUNDHOLE}, {}, "missing_finished_role"),
        ({"evidence_class": EvidenceClass.PROVISIONAL}, {}, "provisional_evidence"),
        ({"evidence_class": EvidenceClass.COUPON}, {}, "provisional_evidence"),
        ({"authority_id": None}, {}, "missing_authority"),
        ({"calibration": None}, {}, "missing_calibration"),
        ({"variant": "dreadnought"}, {"variant": "dreadnought"}, "bad_variant"),
        ({"revision": "unknown"}, {"revision": "unknown"}, "unknown_revision"),
        ({}, {"center_x": None}, "missing_center"),
    ],
)
def test_scoped_boundary_rejects_incomplete_records(perimeter_override, soundhole_override, code) -> None:
    with pytest.raises(DatumContractError) as caught:
        _resolve(_perimeter(**perimeter_override), _soundhole(**soundhole_override))
    assert caught.value.code == code


def test_mirrored_fixture_and_extra_scale_are_rejected() -> None:
    source = _frame("fixture")
    mirrored = _frame("mirrored")
    with pytest.raises(DatumContractError) as reflected:
        resolve_j45(
            replace(_perimeter(), frame=source),
            replace(_soundhole(), frame=source),
            (reflection_x(source, mirrored, "mirror"),),
        )
    assert reflected.value.code == "mirrored_fixture"

    clockwise = tuple(reversed(LINE_VERTICES))
    with pytest.raises(DatumContractError) as wound:
        _resolve(_perimeter(clockwise))
    assert wound.value.code == "mirrored_fixture"

    from app.instrument_geometry.datum import DirectedTransform

    scaled = DirectedTransform(
        "double", source, _frame("scaled"),
        2.0, 0.0, 0.0, 2.0, 0.0, 0.0, False, False,
    )
    with pytest.raises(DatumContractError) as extra:
        resolve_j45(
            replace(_perimeter(), frame=source),
            replace(_soundhole(), frame=source),
            (scaled,),
        )
    assert extra.value.code == "extra_scale"


def test_stored_outline_is_a_candidate_and_not_scoped_output() -> None:
    assert J45_BULGE_SEGMENT == "vertex_to_next_including_close"
    assert len(J45_BODY_OUTLINE_WITH_BULGE) == len(J45_BODY_OUTLINE) == 30
    for index, row in enumerate(J45_BODY_OUTLINE_WITH_BULGE):
        assert (row[0], row[1]) == J45_BODY_OUTLINE[index]
        assert len(row) == 5
    candidate = stored_j45_perimeter_candidate()
    assert candidate.role is FeatureRole.INSET
    assert candidate.evidence_class is EvidenceClass.SOURCE_CANDIDATE
    design = _frame("design")
    with pytest.raises(DatumContractError) as caught:
        resolve_j45(
            candidate,
            replace(_soundhole(), frame=candidate.frame, revision=candidate.revision),
            (translation(candidate.frame, design, 0.0, 0.0, "to-datum"),),
        )
    assert caught.value.code == "inset_substitution"


def test_scoped_soundhole_bypasses_the_bounding_box_estimate() -> None:
    resolved = _resolve()
    result = AcousticBodyGenerator.from_style("j45", resolved_j45=resolved).generate_outline()
    assert result.soundhole_center == pytest.approx((12.0, 5.0))
    assert result.soundhole_diameter_mm == pytest.approx(4.0)
    assert result.scale_factor == 1.0
    assert result.provisional is True  # synthetic is preview only; see test_ltb_j45_emission_gate
    assert result.points[0] == pytest.approx((0.0, 0.0))
    xs = [point[0] for point in result.points]
    ys = [point[1] for point in result.points]
    legacy_center = (sum(xs) / len(xs), min(ys) + 0.30 * (max(ys) - min(ys)))
    assert legacy_center == pytest.approx((20.0, 9.0))
    assert result.soundhole_center != pytest.approx(legacy_center)
    assert any("Not manufacturing output." in note for note in result.notes)
    assert any("Cutter compensation is not applied." in note for note in result.notes)

    with pytest.raises(DatumContractError) as scaled:
        AcousticBodyGenerator.from_style("j45", scale=2.0, resolved_j45=resolved).generate_outline()
    assert scaled.value.code == "extra_scale"


def test_legacy_outline_remains_available_to_existing_readers() -> None:
    assert get_body_outline("j45", detailed=True) == J45_BODY_OUTLINE
    dreadnought = get_body_outline("dreadnought", detailed=True)
    assert len(dreadnought) >= 10
    assert all(len(point) == 2 for point in dreadnought)


def test_unscoped_j45_preview_uses_full_size_brunel_v5(client) -> None:
    response = client.post(
        "/api/cam/guitar/acoustic/preview",
        json={"style": "j45", "scale": 1.0, "include_svg": True},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["width_mm"], body["length_mm"]) == pytest.approx((405.31, 511.18), abs=0.01)
    assert body["points"][0] == [0.0, 0.0]
    assert body["point_count"] > len(J45_BODY_OUTLINE)
    assert body["soundhole"]["center"] == {"x": 0.0, "y": 152.4}
    assert body["soundhole"]["diameter_mm"] == pytest.approx(101.6)
    assert body["scale_factor"] == 1.0
    assert body["provisional"] is True
    assert body["evidence_class"] == "drawing"
    assert any("brunel-2009-v5" in note for note in body["notes"])
    assert "DRAWING - NOT FOR CAM" in body["svg"]
    assert {"project_id", "mould_review", "gcode", "toolpath"}.isdisjoint(body)


@pytest.mark.parametrize("scale", [0.5, 2.0, 1.000001])
def test_unscoped_j45_preview_refuses_nonunit_scale(client, scale: float) -> None:
    response = client.post(
        "/api/cam/guitar/acoustic/preview", json={"style": "j45", "scale": scale},
    )
    assert response.status_code == 422, response.text
    assert response.json()["detail"]["datum_code"] == "extra_scale"


def test_dreadnought_preview_keeps_its_existing_role(client) -> None:
    current = client.post(
        "/api/cam/guitar/acoustic/preview",
        json={"style": "dreadnought", "scale": 1.0, "include_svg": True},
    )
    assert current.status_code == 200, current.text
    current_body = current.json()
    assert current_body["style"] == "dreadnought"
    assert current_body["provisional"] is False
    assert current_body["point_count"] >= 10
    assert "PROVISIONAL" not in current_body["svg"]
