"""J45-PLATES-001 phase 2: top and back outlines stay separate from Brunel v5.

Brace footprints stay null until a recovered sheet is pinned. Legacy
stations and the approximate J-45 brace preset must not fill those holes.
Synthetic controls are refusal checks, not drawing evidence.
"""

from __future__ import annotations

import copy
from pathlib import Path

import pytest

from app.instrument_geometry.body.j45_datum import perimeter_bounds, profile_measures
from app.instrument_geometry.body.j45_plates import (
    BACK_MEMBER_IDS,
    REVIEW_BANNER,
    TOP_MEMBER_IDS,
    design_review_svg,
    load_plate_design_record,
    plate_review_record,
    refuse_clockwise_area,
    refuse_inset_role,
    refuse_mirrored_registration,
    require_handedness,
    require_single_unit_hop,
    require_v5_revision,
    resolve_plate_pair,
    unchanged_mould_clearance_mm,
    v5_master_counts,
)
from app.instrument_geometry.body.j45_v5 import (
    BRUNEL_V5_REVISION,
    inch_to_millimetre_hop,
    resolve_brunel_v5,
)
from app.instrument_geometry.datum import (
    DatumContractError,
    FeatureRole,
    Frame,
    LinearUnits,
    unit_change,
)

_REPO = Path(__file__).resolve().parents[3]
_REVIEW = _REPO / "docs" / "dev-orders" / "j45-plates-001"
_PLATES_SOURCE = (
    Path(__file__).resolve().parents[1]
    / "app"
    / "instrument_geometry"
    / "body"
    / "j45_plates.py"
)


def test_v5_masters_stay_the_finished_perimeter_and_soundhole() -> None:
    resolved = resolve_brunel_v5()
    assert resolved.revision == BRUNEL_V5_REVISION
    assert v5_master_counts() == (30, 28)
    assert resolved.perimeter.segments[0].bulge == pytest.approx(0.007812)
    bounds = perimeter_bounds(resolved.perimeter)
    assert round(bounds["max_x"] - bounds["min_x"], 3) == 405.314
    assert round(bounds["max_y"] - bounds["min_y"], 3) == 511.175
    assert resolved.soundhole.center == pytest.approx((0.0, 152.4))
    assert resolved.soundhole.diameter == pytest.approx(101.6)
    assert unchanged_mould_clearance_mm() == 0.0


def test_top_and_back_share_the_finished_outline_and_stay_separate() -> None:
    pair = resolve_plate_pair()
    top = plate_review_record(pair.top)
    back = plate_review_record(pair.back)
    v5 = resolve_brunel_v5()
    assert top["vertices_mm"] == [
        {"x_mm": segment.start[0], "y_mm": segment.start[1], "bulge": segment.bulge}
        for segment in v5.perimeter.segments
    ]
    assert top["vertices_mm"] == back["vertices_mm"]
    assert top["vertex_count"] == 30
    assert top["arc_count"] == 28
    assert top["soundhole"]["diameter_mm"] == pytest.approx(101.6)
    assert back["soundhole"] is None
    assert pair.back.soundhole is None
    assert top["complete"] is False
    assert back["complete"] is False
    assert top["machining"] == "closed"


def test_members_are_dispositioned_once_and_left_unset() -> None:
    pair = resolve_plate_pair()
    assert tuple(row["id"] for row in pair.top.members) == TOP_MEMBER_IDS
    assert tuple(row["id"] for row in pair.back.members) == BACK_MEMBER_IDS
    for row in pair.top.members + pair.back.members:
        assert row["footprint_mm"] is None
        assert row["section_mm"] is None
        assert row["evidence_locator"] is None
        assert row["source_sha256"] is None
    assert all(row.get("station_mm") is None for row in pair.back.members)
    record = load_plate_design_record()
    assert "396.87" in record["back"]["excluded_reference"]
    assert "BB-5" not in BACK_MEMBER_IDS


def test_registration_residuals_stay_unmeasured_until_sheets_are_recovered() -> None:
    record = load_plate_design_record()
    assert record["phase"] == 2
    assert record["top"]["registration_check"]["verified"] is False
    assert record["top"]["registration_check"]["residuals_mm"] is None
    assert record["back"]["registration_check"]["verified"] is False
    assert record["back"]["registration_check"]["residuals_mm"] is None
    assert record["back"]["registration_check"]["hypothesis"] is None


def _fresh_plate_record() -> dict:
    return copy.deepcopy(load_plate_design_record())


def test_unchanged_plate_record_keeps_bridge_blank_and_binding_null() -> None:
    record = load_plate_design_record()
    assert record["top"]["bridge_plate_mm"] is None
    assert record["top"]["blank_allowance_mm"] is None
    assert record["top"]["binding_route"] is None
    assert record["back"]["blank_allowance_mm"] is None
    assert record["back"]["binding_route"] is None
    pair = resolve_plate_pair()
    assert pair.top.complete is False
    assert pair.back.complete is False
    assert pair.top.machining == "closed"


@pytest.mark.parametrize(
    ("plate", "field", "value"),
    [
        ("top", "bridge_plate_mm", {"width_mm": 1.0}),
        ("top", "blank_allowance_mm", 0.0),
        ("back", "binding_route", "channel"),
    ],
)
def test_populated_unresolved_plate_fields_are_refused(
    monkeypatch: pytest.MonkeyPatch, plate: str, field: str, value: object
) -> None:
    record = _fresh_plate_record()
    record[plate][field] = value
    monkeypatch.setattr(
        "app.instrument_geometry.body.j45_plates.load_plate_design_record",
        lambda: record,
    )
    with pytest.raises(DatumContractError, match=field):
        resolve_plate_pair()


def test_unresolved_plate_inputs_are_not_filled_from_legacy_or_other_builds() -> None:
    pair = resolve_plate_pair()
    for plate in (pair.top, pair.back):
        assert plate.thickness_mm is None
        assert plate.material is None
        assert plate.grain is None
        assert plate.dome is None
    source = _PLATES_SOURCE.read_text(encoding="utf-8")
    assert "get_j45_bracing" not in source
    assert "flat_top_plate_thickness" not in source
    assert "22.23" not in source
    assert "2.4" not in source
    assert "3.18" not in source


def test_an_unresolved_back_does_not_disable_the_top() -> None:
    pair = resolve_plate_pair()
    assert pair.top.soundhole is not None
    assert pair.top.perimeter.segments
    assert pair.back.soundhole is None
    assert all(row["footprint_mm"] is None for row in pair.back.members)


@pytest.mark.parametrize(
    ("plate", "member_id", "locator", "source_sha256"),
    [
        ("top", "TB-1", None, None),
        ("top", "TB-1", "I45_B_SIZE_DXF.dxf#handle", None),
        ("back", "BB-1", None, "0" * 64),
    ],
)
def test_a_populated_footprint_without_provenance_is_refused(
    monkeypatch: pytest.MonkeyPatch,
    plate: str,
    member_id: str,
    locator: str | None,
    source_sha256: str | None,
) -> None:
    record = _fresh_plate_record()
    row = next(item for item in record[plate]["members"] if item["id"] == member_id)
    row["footprint_mm"] = [[0.0, 0.0], [1.0, 0.0]]
    row["evidence_locator"] = locator
    row["source_sha256"] = source_sha256
    monkeypatch.setattr(
        "app.instrument_geometry.body.j45_plates.load_plate_design_record",
        lambda: record,
    )
    with pytest.raises(DatumContractError, match="missing provenance"):
        resolve_plate_pair()


def test_a_footprint_from_an_unpinned_source_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record = _fresh_plate_record()
    row = record["top"]["members"][0]
    row["footprint_mm"] = [[0.0, 0.0], [1.0, 0.0]]
    row["evidence_locator"] = "I45_B_SIZE_DXF.dxf#unrecovered"
    row["source_sha256"] = "a" * 64
    monkeypatch.setattr(
        "app.instrument_geometry.body.j45_plates.load_plate_design_record",
        lambda: record,
    )
    with pytest.raises(DatumContractError, match="source is not pinned"):
        resolve_plate_pair()


_TOP_RESIDUALS_MM = {
    "neck_end_mm": 0.0,
    "centreline_mm": 0.0,
    "aperture_mm": 0.0,
    "asymmetric_landmark_mm": 0.0,
}
_BACK_RESIDUALS_MM = {
    "neck_mm": 0.0,
    "tail_mm": 0.0,
    "centreline_mm": 0.0,
    "asymmetric_handedness_mm": 0.0,
}


def _documented_residuals(plate: str) -> dict:
    source = _TOP_RESIDUALS_MM if plate == "top" else _BACK_RESIDUALS_MM
    return dict(source)


def _verified_registration(record: dict, plate: str, source_sha256: object) -> dict:
    check = record[plate]["registration_check"]
    check["verified"] = True
    check["mirrored"] = False
    check["residuals_mm"] = _documented_residuals(plate)
    check["source_sha256"] = source_sha256
    return record


def _load_with_record(monkeypatch: pytest.MonkeyPatch, record: dict) -> None:
    monkeypatch.setattr(
        "app.instrument_geometry.body.j45_plates.load_plate_design_record",
        lambda: record,
    )


def _pin_digest(monkeypatch: pytest.MonkeyPatch, digest: str) -> None:
    monkeypatch.setattr(
        "app.instrument_geometry.body.j45_plates.PINNED_BRACE_SOURCE_SHA256",
        frozenset({digest}),
    )


def _malformed_residuals(plate: str, kind: str) -> object:
    residuals = _documented_residuals(plate)
    first = next(iter(residuals))
    if kind == "string":
        return "0.0"
    if kind == "list":
        return [0.0, 0.0]
    if kind == "empty":
        return {}
    if kind == "missing_key":
        residuals.pop(first)
        return residuals
    if kind == "string_value":
        residuals[first] = "0.0"
        return residuals
    residuals[first] = True
    return residuals


@pytest.mark.parametrize("plate", ["top", "back"])
@pytest.mark.parametrize(
    "kind",
    ["string", "list", "empty", "missing_key", "string_value", "bool_value"],
)
def test_a_verified_registration_with_malformed_residuals_is_refused(
    monkeypatch: pytest.MonkeyPatch, plate: str, kind: str
) -> None:
    digest = "a" * 64
    record = _verified_registration(_fresh_plate_record(), plate, digest)
    record[plate]["registration_check"]["residuals_mm"] = _malformed_residuals(plate, kind)
    _pin_digest(monkeypatch, digest)
    _load_with_record(monkeypatch, record)
    with pytest.raises(DatumContractError, match=rf"{plate} registration residuals_mm"):
        resolve_plate_pair()


@pytest.mark.parametrize("plate", ["top", "back"])
def test_a_verified_registration_with_an_unpinned_digest_is_refused(
    monkeypatch: pytest.MonkeyPatch, plate: str
) -> None:
    record = _verified_registration(_fresh_plate_record(), plate, "a" * 64)
    _load_with_record(monkeypatch, record)
    with pytest.raises(DatumContractError, match=rf"{plate} registration source_sha256 is not pinned"):
        resolve_plate_pair()


@pytest.mark.parametrize("plate", ["top", "back"])
@pytest.mark.parametrize("source_sha256", ["not-a-digest", "a" * 63, "g" * 64, 1])
def test_a_verified_registration_with_a_malformed_digest_is_refused(
    monkeypatch: pytest.MonkeyPatch, plate: str, source_sha256: object
) -> None:
    record = _verified_registration(_fresh_plate_record(), plate, source_sha256)
    _load_with_record(monkeypatch, record)
    with pytest.raises(DatumContractError, match=rf"{plate} registration source_sha256 format"):
        resolve_plate_pair()


@pytest.mark.parametrize("plate", ["top", "back"])
@pytest.mark.parametrize("value", ["true", 1, None])
def test_verified_that_is_not_a_boolean_is_refused(
    monkeypatch: pytest.MonkeyPatch, plate: str, value: object
) -> None:
    record = _fresh_plate_record()
    record[plate]["registration_check"]["verified"] = value
    _load_with_record(monkeypatch, record)
    with pytest.raises(DatumContractError, match=rf"{plate} registration verified is not a boolean"):
        resolve_plate_pair()


@pytest.mark.parametrize("plate", ["top", "back"])
@pytest.mark.parametrize("value", ["true", 1])
def test_mirrored_that_is_not_a_boolean_is_refused(
    monkeypatch: pytest.MonkeyPatch, plate: str, value: object
) -> None:
    record = _fresh_plate_record()
    record[plate]["registration_check"]["mirrored"] = value
    _load_with_record(monkeypatch, record)
    with pytest.raises(DatumContractError, match=rf"{plate} registration mirrored is not a boolean"):
        resolve_plate_pair()


@pytest.mark.parametrize("plate", ["top", "back"])
def test_a_verified_registration_with_unset_mirrored_is_refused(
    monkeypatch: pytest.MonkeyPatch, plate: str
) -> None:
    record = _verified_registration(_fresh_plate_record(), plate, "a" * 64)
    record[plate]["registration_check"]["mirrored"] = None
    _load_with_record(monkeypatch, record)
    with pytest.raises(DatumContractError, match=rf"{plate} registration mirrored is not a boolean"):
        resolve_plate_pair()


@pytest.mark.parametrize("plate", ["top", "back"])
def test_a_mirrored_registration_is_refused(
    monkeypatch: pytest.MonkeyPatch, plate: str
) -> None:
    with pytest.raises(DatumContractError, match="mirrored"):
        refuse_mirrored_registration(True)
    record = _fresh_plate_record()
    record[plate]["registration_check"]["mirrored"] = True
    _load_with_record(monkeypatch, record)
    with pytest.raises(DatumContractError, match="mirrored"):
        resolve_plate_pair()


def test_the_unchanged_unverified_record_still_loads() -> None:
    pair = resolve_plate_pair()
    record = load_plate_design_record()
    assert record["top"]["registration_check"]["verified"] is False
    assert record["back"]["registration_check"]["verified"] is False
    assert pair.top.complete is False
    assert pair.back.complete is False


@pytest.mark.parametrize("revision", ["brunel-2009-v4", "j45", "brunel-2009-v5-inset"])
def test_a_wrong_revision_is_refused(revision: str) -> None:
    with pytest.raises(DatumContractError, match="brunel-2009-v5"):
        resolve_plate_pair(revision)


def test_inset_mirror_units_and_handedness_controls_are_refused() -> None:
    with pytest.raises(DatumContractError, match="inset"):
        refuse_inset_role(FeatureRole.INSET)
    with pytest.raises(DatumContractError, match="clockwise"):
        refuse_clockwise_area(-1.0)
    hop = inch_to_millimetre_hop()
    second = unit_change(
        hop.destination,
        Frame("plate_inch_again", LinearUnits.INCH, "neck_end_on_centerline", "+X_bass", "+Y_tail"),
        "second-unit",
    )
    with pytest.raises(DatumContractError, match="double_conversion"):
        require_single_unit_hop((hop, second))
    mirrored = Frame("mirrored", LinearUnits.MILLIMETRE, "neck_end_on_centerline", "+X_treble", "+Y_tail")
    with pytest.raises(DatumContractError, match="handedness"):
        require_handedness(mirrored)
    require_v5_revision(BRUNEL_V5_REVISION)
    measures = profile_measures(resolve_brunel_v5().perimeter)
    refuse_clockwise_area(measures["signed_area"])


def test_design_review_overlays_keep_the_banner_and_omit_back_cutouts() -> None:
    top_svg = design_review_svg("top")
    back_svg = design_review_svg("back")
    assert REVIEW_BANNER in top_svg
    assert REVIEW_BANNER in back_svg
    assert "<circle" in top_svg
    assert "<circle" not in back_svg
    assert "TB-1" in top_svg
    assert "BB-1" in back_svg
    assert "source unrecovered" in top_svg
    assert "source unrecovered" in back_svg
    assert (_REVIEW / "top-design-review.svg").read_text(encoding="utf-8") == top_svg
    assert (_REVIEW / "back-design-review.svg").read_text(encoding="utf-8") == back_svg
