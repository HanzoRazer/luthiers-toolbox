"""Synthetic Benedetto headstock contract. Fixture numbers stay in this file.

Readback tolerance for the serialized twin is 1e-6 mm. These comparisons use
the same tolerance against the independent map X = 25.4(x-2), Y = 25.4(8-y).
"""

from __future__ import annotations

import math
from dataclasses import replace

import pytest

from app.instrument_geometry.datum import (
    DatumContractError,
    DirectedTransform,
    EvidenceClass,
    FeatureRole,
    Frame,
    LinearUnits,
    Provenance,
)
from app.instrument_geometry.headstock.benedetto_datum import (
    BenedettoSource,
    OutlineVertex,
    TunerSpec,
    resolve_benedetto,
)

TOLERANCE_MM = 1e-6
INCH_TO_MM = 25.4
OUTLINE = (
    (1.125, 8.0),
    (0.55, 7.45),
    (0.55, 4.10),
    (1.45, 3.55),
    (3.45, 3.70),
    (3.45, 7.45),
    (2.875, 8.0),
)
TUNER_SOURCES = (
    ("bass-1", "bass", (1.0, 7.0)),
    ("bass-2", "bass", (1.0, 6.0)),
    ("bass-3", "bass", (1.0, 5.0)),
    ("treble-1", "treble", (3.0, 7.0)),
    ("treble-2", "treble", (3.0, 6.0)),
    ("treble-3", "treble", (3.0, 5.0)),
)


def mapped(point: tuple[float, float]) -> tuple[float, float]:
    """Independent nut-frame map. Y increases toward the neck in the source."""
    x_coord, y_coord = point
    return (INCH_TO_MM * (x_coord - 2.0), INCH_TO_MM * (8.0 - y_coord))


def _frame(frame_id: str, units: LinearUnits) -> Frame:
    return Frame(frame_id, units, "nut_midpoint" if frame_id != "drawing" else "drawing", "treble",
                 "toward_tip" if frame_id != "drawing" else "toward_neck")


def drawing_hop(
    source: Frame,
    destination: Frame,
    *,
    a11: float = INCH_TO_MM,
    a22: float = -INCH_TO_MM,
    tx: float = -2.0 * INCH_TO_MM,
    ty: float = 8.0 * INCH_TO_MM,
    reflection: bool = True,
    converts: bool = True,
) -> DirectedTransform:
    return DirectedTransform(
        "drawing-to-nut", source, destination, a11, 0.0, 0.0, a22, tx, ty, reflection, converts,
    )


def export_hop(source: Frame, destination: Frame) -> DirectedTransform:
    return DirectedTransform(
        "nut-to-export", source, destination, 1.0, 0.0, 0.0, 1.0, 0.0, 0.0, False, False,
    )


def synthetic_source(**overrides) -> BenedettoSource:
    drawing = _frame("drawing", LinearUnits.INCH)
    nut = _frame("nut", LinearUnits.MILLIMETRE)
    export = _frame("export", LinearUnits.MILLIMETRE)
    source = BenedettoSource(
        instrument="benedetto",
        variant="17",
        revision="synthetic-1",
        locator="tests/test_ltb_benedetto_datum.py",
        frame=drawing,
        evidence_class=EvidenceClass.SYNTHETIC,
        nut_bass=(1.125, 8.0),
        nut_treble=(2.875, 8.0),
        outline=tuple(OutlineVertex(point) for point in OUTLINE),
        tuners=tuple(
            TunerSpec(feature_id, side, center, 0.375) for feature_id, side, center in TUNER_SOURCES
        ),
        fiducial_id="fiducial",
        fiducial=(2.5, 4.0),
        hops=(drawing_hop(drawing, nut), export_hop(nut, export)),
    )
    return replace(source, **overrides)


def test_existing_j45_roles_still_construct() -> None:
    for role in (FeatureRole.FINISHED_OUTSIDE, FeatureRole.SOUNDHOLE, FeatureRole.INSET):
        record = Provenance("j45", "rev", "loc", role, EvidenceClass.SYNTHETIC, ("hop",), "software")
        assert record.feature_role is role


def test_absolute_fixture_lands_on_the_independent_map() -> None:
    resolved = resolve_benedetto(synthetic_source())
    assert resolved.nut_bass_mm == pytest.approx((-22.225, 0.0), abs=TOLERANCE_MM)
    assert resolved.nut_treble_mm == pytest.approx((22.225, 0.0), abs=TOLERANCE_MM)
    assert resolved.nut_span_mm == pytest.approx(44.45, abs=TOLERANCE_MM)
    for exported, source_point in zip(resolved.outline_mm, OUTLINE):
        assert exported == pytest.approx(mapped(source_point), abs=TOLERANCE_MM)
    assert resolved.fiducial_mm == pytest.approx((12.7, 101.6), abs=TOLERANCE_MM)
    assert resolved.export_frame.units is LinearUnits.MILLIMETRE
    assert resolved.export_frame.y_axis == "toward_tip"
    assert {item.evidence_class for item in resolved.provenance} == {EvidenceClass.SYNTHETIC}


def test_tuner_centers_and_diameter_follow_the_same_map() -> None:
    by_id = {tuner.feature_id: tuner for tuner in resolve_benedetto(synthetic_source()).tuners}
    for feature_id, _side, center in TUNER_SOURCES:
        tuner = by_id[feature_id]
        assert tuner.center_mm == pytest.approx(mapped(center), abs=TOLERANCE_MM)
        assert tuner.radius_mm == pytest.approx(4.7625, abs=TOLERANCE_MM)
    assert by_id["bass-1"].center_mm[0] == pytest.approx(-25.4, abs=TOLERANCE_MM)
    assert by_id["treble-1"].center_mm[0] == pytest.approx(25.4, abs=TOLERANCE_MM)
    assert by_id["bass-3"].center_mm[1] == pytest.approx(76.2, abs=TOLERANCE_MM)


def test_signed_fiducial_is_what_distinguishes_a_mirror() -> None:
    expected = [mapped(center) for _feature, _side, center in TUNER_SOURCES]
    mirrored = [(-x_coord, y_coord) for x_coord, y_coord in expected]
    assert all(math.isclose(abs(left[0]), abs(right[0])) for left, right in zip(expected, mirrored))
    assert mapped((2.5, 4.0))[0] == pytest.approx(12.7, abs=TOLERANCE_MM)
    assert -mapped((2.5, 4.0))[0] == pytest.approx(-12.7, abs=TOLERANCE_MM)


@pytest.mark.parametrize(
    ("mutate", "code"),
    [
        ("shift", "nut_frame"),
        ("mirror", "axis_conflict"),
        ("omit_flip", "axis_conflict"),
        ("scale", "extra_scale"),
        ("units", "bad_frame"),
        ("double", "double_conversion"),
        ("frame_id", "bad_frame"),
    ],
)
def test_bad_hops_are_refused(mutate: str, code: str) -> None:
    source = synthetic_source()
    drawing, export = source.hops
    if mutate == "shift":
        drawing = replace(drawing, tx=drawing.tx + 1.0)
    elif mutate == "mirror":
        drawing = replace(drawing, a11=-INCH_TO_MM, a22=-INCH_TO_MM, tx=2.0 * INCH_TO_MM, declares_reflection=False)
    elif mutate == "omit_flip":
        drawing = replace(drawing, a22=INCH_TO_MM, ty=-8.0 * INCH_TO_MM, declares_reflection=False)
    elif mutate == "scale":
        drawing = replace(drawing, a11=2 * INCH_TO_MM, a22=-2 * INCH_TO_MM, tx=-4.0 * INCH_TO_MM, ty=16.0 * INCH_TO_MM)
    elif mutate == "units":
        inch_nut = replace(drawing.destination, units=LinearUnits.INCH)
        inch_export = replace(export.destination, units=LinearUnits.INCH)
        drawing = replace(
            drawing, destination=inch_nut, a11=1.0, a22=-1.0, tx=-2.0, ty=8.0,
            applies_unit_conversion=False,
        )
        export = replace(export, source=inch_nut, destination=inch_export)
    elif mutate == "double":
        inch_export = Frame("export-inch", LinearUnits.INCH, "nut_midpoint", "treble", "toward_tip")
        export = DirectedTransform(
            "second-conversion", drawing.destination, inch_export,
            1.0 / INCH_TO_MM, 0.0, 0.0, 1.0 / INCH_TO_MM, 0.0, 0.0, False, True,
        )
    else:
        collided = replace(export.source, origin_name="other-origin")
        export = replace(export, source=collided)
    with pytest.raises(DatumContractError) as caught:
        resolve_benedetto(replace(source, hops=(drawing, export)))
    assert caught.value.code == code


@pytest.mark.parametrize(
    ("overrides", "code"),
    [
        ({"revision": ""}, "missing_revision"),
        ({"locator": ""}, "missing_locator"),
        ({"evidence_class": EvidenceClass.PROVISIONAL}, "provisional_evidence"),
        ({"evidence_class": EvidenceClass.SOURCE_CANDIDATE}, "provisional_evidence"),
        ({"evidence_class": EvidenceClass.DRAWING}, "evidence_not_accepted"),
        ({"fiducial_id": ""}, "missing_fiducial"),
        ({"outline": (OutlineVertex((0.0, 0.0), "arc"),)}, "unsupported_entity"),
        ({"fiducial": (2.0, 4.0)}, "symmetric_reference"),
    ],
)
def test_incomplete_records_are_refused(overrides: dict, code: str) -> None:
    with pytest.raises(DatumContractError) as caught:
        resolve_benedetto(synthetic_source(**overrides))
    assert caught.value.code == code


def test_tuner_identity_and_diameter_are_refused() -> None:
    source = synthetic_source()
    short = source.tuners[:-1]
    duplicated = source.tuners[:-1] + (replace(source.tuners[-1], feature_id="bass-1"),)
    stacked = source.tuners[:-1] + (replace(source.tuners[-1], center=source.tuners[0].center),)
    flat = source.tuners[:-1] + (replace(source.tuners[-1], diameter=0.0),)
    for broken, code in (
        (short, "tuner_count"),
        (duplicated, "duplicate_tuner"),
        (stacked, "duplicate_tuner"),
        (flat, "bad_diameter"),
    ):
        with pytest.raises(DatumContractError) as caught:
            resolve_benedetto(replace(source, tuners=broken))
        assert caught.value.code == code


@pytest.mark.parametrize("reserved", ["outline", "nut", "nut-span", "legend"])
def test_resolver_refuses_writer_ids_for_source_features(reserved: str) -> None:
    """The resolver itself closes the namespace; the writer's check is a second line."""
    with pytest.raises(DatumContractError) as fiducial:
        resolve_benedetto(synthetic_source(fiducial_id=reserved))
    assert fiducial.value.code == "duplicate_feature"
    source = synthetic_source()
    tuners = source.tuners[:-1] + (replace(source.tuners[-1], feature_id=reserved),)
    with pytest.raises(DatumContractError) as tuner:
        resolve_benedetto(replace(source, tuners=tuners))
    assert tuner.value.code == "duplicate_tuner"


def test_nonfinite_and_overflow_write_no_resolved_point() -> None:
    source = synthetic_source()
    infinite = source.tuners[:-1] + (replace(source.tuners[-1], center=(math.nan, 0.0)),)
    overflowing = source.tuners[:-1] + (replace(source.tuners[-1], center=(1e308, 0.0)),)
    for broken in (infinite, overflowing):
        with pytest.raises(DatumContractError) as caught:
            resolve_benedetto(replace(source, tuners=broken))
        assert caught.value.code == "nonfinite"
