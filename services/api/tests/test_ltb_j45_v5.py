"""New J-45 projects start from the Brunel 2009 v5 drawing.

The numbers below are read back from the resolved perimeter, not copied from
the record's stated bounding box. The legacy chord outline, the 1/8 inch
inset, and the bounding-box soundhole rule must not come back.
"""

from __future__ import annotations

import pytest

from app.generators.acoustic_body_generator import AcousticBodyGenerator
from app.generators.acoustic_j45_adapter import starting_geometry_for_project
from app.instrument_geometry.body.j45_bulge import J45_BODY_OUTLINE
from app.instrument_geometry.body.j45_datum import perimeter_bounds
from app.instrument_geometry.body.j45_v5 import (
    BRUNEL_V5_REVISION,
    J45_STARTING_GEOMETRY_KEY,
    arc_count,
    inches_from_mm,
    resolve_brunel_v5,
)
from app.instrument_geometry.datum import DatumContractError, EvidenceClass
from app.projects.model_seeding import create_design_state_from_model_id
from app.schemas.instrument_project import BodyConfig, InstrumentCategory, InstrumentProjectData


INSET_WIDTH_IN = 15.688


def _seeded_j45():
    state = create_design_state_from_model_id("j_45")
    assert state is not None
    return state


def test_drawing_record_resolves_without_a_second_reflection_or_a_synthetic_label() -> None:
    resolved = resolve_brunel_v5()
    assert resolved.evidence_class is EvidenceClass.DRAWING
    assert resolved.revision == BRUNEL_V5_REVISION
    assert resolved.perimeter.provenance.transform_ids == ("inch-to-mm",)
    assert len(resolved.perimeter.segments) == 30
    assert arc_count(resolved) == 28
    assert resolved.perimeter.segments[0].bulge == pytest.approx(0.007812)
    assert resolved.perimeter.segments[0].start == pytest.approx((0.0, 0.0))
    bounds = perimeter_bounds(resolved.perimeter)
    assert round(inches_from_mm(bounds["max_x"] - bounds["min_x"]), 4) == 15.9573
    assert round(inches_from_mm(bounds["max_y"] - bounds["min_y"]), 4) == 20.125
    assert resolved.soundhole.center[0] == pytest.approx(0.0)
    assert inches_from_mm(resolved.soundhole.center[1]) == pytest.approx(6.0)
    assert inches_from_mm(resolved.soundhole.diameter) == pytest.approx(4.0)


def _seeded_geometry():
    state = _seeded_j45()
    assert state.body_config is not None
    assert state.custom_data is not None
    record = state.custom_data[J45_STARTING_GEOMETRY_KEY]
    geometry = starting_geometry_for_project(state)
    assert geometry is not None
    return state, record, geometry


def test_new_j45_project_stores_the_v5_revision_and_the_existing_scale() -> None:
    state, record, _geometry = _seeded_geometry()
    assert state.body_config is not None
    assert state.body_config.acoustic_body_style_id == "j45"
    assert record["revision"] == BRUNEL_V5_REVISION
    assert state.spec is not None
    assert state.spec.scale_length_mm == pytest.approx(628.65)
    assert state.spec.fret_count == 20
    assert state.spec.body_join_fret == 14


def test_readback_is_thirty_vertices_and_the_arc_bounds() -> None:
    _state, _body, geometry = _seeded_geometry()
    payload = geometry.to_dict()
    assert payload["vertex_count"] == 30
    assert payload["arc_count"] == 28
    assert payload["evidence_class"] == EvidenceClass.DRAWING.value
    assert payload["geometry_source"]["status"] == "drawing"
    assert payload["provisional"] is True
    assert round(inches_from_mm(geometry.outline.width_mm), 4) == 15.9573
    assert round(inches_from_mm(geometry.outline.length_mm), 4) == 20.125
    assert geometry.outline.soundhole_center is not None
    assert geometry.outline.soundhole_center[0] == pytest.approx(0.0)
    assert inches_from_mm(geometry.outline.soundhole_center[1]) == pytest.approx(6.0)
    assert inches_from_mm(geometry.outline.soundhole_diameter_mm) == pytest.approx(4.0)
    assert inches_from_mm(geometry.outline.depth_neck_mm) == pytest.approx(3.875)
    assert inches_from_mm(geometry.outline.depth_endblock_mm) == pytest.approx(4.875)


def test_readback_is_not_the_chord_outline_inset_or_bbox_soundhole() -> None:
    _state, _body, geometry = _seeded_geometry()
    assert geometry.outline.soundhole_center is not None
    assert geometry.outline.points[0] == pytest.approx((0.0, 0.0))
    assert geometry.outline.points[0] != pytest.approx(J45_BODY_OUTLINE[0])
    assert geometry.outline.width_mm != pytest.approx(398.5, abs=1.0)
    assert inches_from_mm(geometry.outline.width_mm) != pytest.approx(INSET_WIDTH_IN, abs=0.05)
    bounds = geometry.outline.bounding_box
    bbox_rule_y = bounds["min_y"] + 0.30 * (bounds["max_y"] - bounds["min_y"])
    assert geometry.outline.soundhole_center[1] != pytest.approx(bbox_rule_y, abs=0.2)


def test_mold_cavity_reference_is_the_stored_perimeter() -> None:
    _state, record, geometry = _seeded_geometry()
    cavity = geometry.to_dict()["mold_cavity"]
    assert cavity["role"] == "mold_cavity_reference"
    assert cavity["consumer"] is None
    assert cavity["includes_inset"] is False
    assert cavity["vertex_count"] == 30
    assert cavity["arc_count"] == 28
    assert cavity["vertices_mm"] == record["finished_perimeter_mm"]


def test_mold_cavity_reference_records_j_d6() -> None:
    """One comparison. A row of asserts here crosses the complexity gate."""
    _state, _record, geometry = _seeded_geometry()
    cavity = geometry.to_dict()["mold_cavity"]
    assert {
        "clearance_mm": cavity["clearance_mm"],
        "kerf_allowance_mm": cavity["kerf_allowance_mm"],
        "trim_allowance_mm": cavity["trim_allowance_mm"],
        "cut_side": cavity["cut_side"],
        "cutter_center": cavity["cutter_center"],
        "cut_direction_required": cavity["cut_direction_required"],
        "outer_edge": cavity["outer_edge"],
        "width_mm": round(cavity["width_mm"], 3),
        "length_mm": round(cavity["length_mm"], 3),
        "acceptance_width_mm": cavity["acceptance_width_mm"],
        "acceptance_length_mm": cavity["acceptance_length_mm"],
        "acceptance_tolerance_mm": cavity["acceptance_tolerance_mm"],
        "construction": cavity["construction"],
        "admits_evidence": cavity["admits_evidence"],
    } == {
        "clearance_mm": 0.0,
        "kerf_allowance_mm": 0.0,
        "trim_allowance_mm": 0.0,
        "cut_side": "inside",
        "cutter_center": "-r",
        "cut_direction_required": True,
        "outer_edge": "stock",
        "width_mm": 405.314,
        "length_mm": 511.175,
        "acceptance_width_mm": 405.314,
        "acceptance_length_mm": 511.175,
        "acceptance_tolerance_mm": None,
        "construction": None,
        "admits_evidence": None,
    }


def test_other_styles_and_saved_projects_do_not_receive_v5() -> None:
    dreadnought = create_design_state_from_model_id("dreadnought")
    assert dreadnought is not None
    assert dreadnought.body_config is not None
    assert dreadnought.body_config.acoustic_body_style_id == "dreadnought"
    assert dreadnought.custom_data is None
    assert starting_geometry_for_project(dreadnought) is None
    saved = InstrumentProjectData(
        instrument_type=InstrumentCategory.ACOUSTIC_GUITAR,
        body_config=BodyConfig(acoustic_body_style_id="round_shoulder"),
    )
    assert starting_geometry_for_project(saved) is None
    assert starting_geometry_for_project(None) is None


def test_a_project_edit_stays_on_the_project() -> None:
    state = _seeded_j45()
    edited = state.model_copy(deep=True)
    assert edited.custom_data is not None
    edited.custom_data[J45_STARTING_GEOMETRY_KEY]["soundhole_center_y_mm"] = 150.0
    geometry = starting_geometry_for_project(edited)
    assert geometry is not None
    assert geometry.outline.soundhole_center is not None
    assert geometry.outline.soundhole_center[1] == pytest.approx(150.0)
    assert geometry.source["status"] == "edited_from_drawing"
    assert geometry.outline.evidence_class == EvidenceClass.PROVISIONAL.value
    assert resolve_brunel_v5().soundhole.center[1] == pytest.approx(6.0 * 25.4)


def test_drawing_v5_still_refuses_gcode() -> None:
    generator = AcousticBodyGenerator.from_style(
        "j45", resolved_j45=resolve_brunel_v5(), spindle_rpm=12000,
    )
    with pytest.raises(DatumContractError) as caught:
        generator.generate_perimeter_gcode(cut_direction="climb")
    assert caught.value.code == "provisional_evidence"


def test_legacy_unscoped_preview_is_still_the_chord_outline(client) -> None:
    legacy = client.post("/api/cam/guitar/acoustic/preview", json={"style": "j45", "scale": 1.0})
    assert legacy.status_code == 200, legacy.text
    body = legacy.json()
    assert body["point_count"] == 30
    assert body["provisional"] is True
    assert "vertex_count" not in body
    assert body["soundhole"]["diameter_mm"] == pytest.approx(101.6)


# --- the project-aware preview reads the stored record back ---------------------

import json
import math
import uuid
from datetime import datetime, timezone
from unittest.mock import MagicMock

from fastapi.testclient import TestClient


@pytest.fixture
def projects():
    """POST /api/projects and the project preview against one in-memory store.

    Each save is a JSON round trip, as the database column is.
    """
    from app.auth.deps import get_current_principal, get_optional_principal
    from app.auth.principal import Principal
    from app.db.session import get_db
    from app.main import app

    principal = Principal(user_id=str(uuid.uuid4()), roles={"user"}, email="t@example.com")
    store: dict = {}

    def refresh(project):
        if project.id is None:
            project.id = uuid.uuid4()
        project.data = json.loads(json.dumps(project.data))
        project.created_at = project.updated_at = datetime(2026, 12, 11, tzinfo=timezone.utc)
        project.archived_at = None
        store[project.id] = project

    db = MagicMock()
    db.refresh.side_effect = refresh
    db.get.side_effect = lambda _model, pid: store.get(pid)
    who = {"principal": principal}
    app.dependency_overrides[get_current_principal] = lambda: principal
    app.dependency_overrides[get_optional_principal] = lambda: who["principal"]
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as client:
        yield client, store, who
    app.dependency_overrides.clear()


def _create(client, model_id="j_45") -> str:
    made = client.post("/api/projects", json={"name": "J-45", "model_id": model_id})
    assert made.status_code == 201, made.text
    return made.json()["project_id"]


def _preview(client, project_id, **extra):
    return client.post(
        "/api/cam/guitar/acoustic/preview", json={"style": "j45", "project_id": project_id, **extra},
    )


def _record(store, project_id) -> dict:
    return store[uuid.UUID(project_id)].data["custom_data"][J45_STARTING_GEOMETRY_KEY]


def test_a_created_and_reloaded_j45_project_previews_the_v5_contour(projects) -> None:
    client, store, _who = projects
    project_id = _create(client)
    response = _preview(client, project_id)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["project_id"] == project_id
    assert body["vertex_count"] == 30 and body["arc_count"] == 28
    assert body["evidence_class"] == EvidenceClass.DRAWING.value
    assert body["geometry_source"] == {"revision": BRUNEL_V5_REVISION, "status": "drawing", "edited_fields": []}
    assert body["mold_cavity"]["source_status"] == "drawing"
    assert body["mold_cavity"]["vertices_mm"] == _record(store, project_id)["finished_perimeter_mm"]
    assert round(inches_from_mm(body["width_mm"]), 2) == pytest.approx(15.96)
    assert body["points"][0] == pytest.approx([0.0, 0.0])
    assert body["soundhole"]["center"]["x"] == pytest.approx(0.0)
    assert inches_from_mm(body["soundhole"]["center"]["y"]) == pytest.approx(6.0, abs=0.001)
    assert inches_from_mm(body["soundhole"]["diameter_mm"]) == pytest.approx(4.0)
    assert "<svg" in body["svg"]


def test_the_project_preview_is_not_the_legacy_chord_outline(projects) -> None:
    client, _store, _who = projects
    body = _preview(client, _create(client)).json()
    legacy = client.post("/api/cam/guitar/acoustic/preview", json={"style": "j45"}).json()
    assert "vertex_count" not in legacy and legacy["points"] != body["points"]
    assert legacy["soundhole"]["center"] != body["soundhole"]["center"]


def test_an_edited_project_is_not_labelled_drawing_evidence(projects) -> None:
    client, store, _who = projects
    project_id = _create(client)
    _record(store, project_id)["soundhole_center_y_mm"] = 150.0
    body = _preview(client, project_id).json()
    assert body["soundhole"]["center"]["y"] == pytest.approx(150.0)
    assert body["geometry_source"]["status"] == "edited_from_drawing"
    assert body["geometry_source"]["edited_fields"] == ["soundhole_center_y_mm"]
    assert body["geometry_source"]["revision"] == BRUNEL_V5_REVISION
    assert body["evidence_class"] == EvidenceClass.PROVISIONAL.value
    assert body["mold_cavity"]["source_status"] == "edited_from_drawing"
    assert any("not drawing evidence" in note for note in body["notes"])


def test_an_edited_perimeter_is_named_as_the_edit(projects) -> None:
    client, store, _who = projects
    project_id = _create(client)
    _record(store, project_id)["finished_perimeter_mm"][5]["bulge"] = 0.0
    body = _preview(client, project_id).json()
    assert body["geometry_source"]["edited_fields"] == ["finished_perimeter_mm"]
    assert body["evidence_class"] == EvidenceClass.PROVISIONAL.value


@pytest.mark.parametrize("break_record", [
    lambda r: r["finished_perimeter_mm"][3].update(x_mm="abc"),
    lambda r: r["finished_perimeter_mm"][3].update(y_mm=None),
    lambda r: r["finished_perimeter_mm"].__setitem__(0, 7),
    lambda r: r.update(finished_perimeter_mm={}),
    lambda r: r.update(finished_perimeter_mm=[]),
    lambda r: r.update(soundhole_diameter_mm="4in"),
    lambda r: r.update(depth_tail_mm=True),
], ids=["text-x", "missing-y", "vertex-not-object", "perimeter-not-list", "no-vertices", "text-diameter", "bool-depth"])
def test_malformed_stored_geometry_is_a_422_naming_the_contract(projects, break_record) -> None:
    client, store, _who = projects
    project_id = _create(client)
    break_record(_record(store, project_id))
    response = _preview(client, project_id)
    assert response.status_code == 422, response.text
    assert response.json()["detail"]["code"] == "DATUM_CONTRACT_REFUSED"
    assert response.json()["detail"]["datum_code"] == "bad_stored_geometry"


def test_a_non_finite_stored_number_is_a_contract_error() -> None:
    state = _seeded_j45()
    state.custom_data[J45_STARTING_GEOMETRY_KEY]["finished_perimeter_mm"][2]["x_mm"] = math.nan
    with pytest.raises(DatumContractError) as caught:
        starting_geometry_for_project(state)
    assert caught.value.code == "bad_stored_geometry"


def test_a_record_that_is_not_an_object_is_a_contract_error() -> None:
    state = _seeded_j45()
    state.custom_data[J45_STARTING_GEOMETRY_KEY] = "brunel-2009-v5"
    with pytest.raises(DatumContractError) as caught:
        starting_geometry_for_project(state)
    assert caught.value.code == "bad_stored_geometry"


def test_project_preview_refuses_without_the_record_owner_scale_or_style(projects) -> None:
    client, _store, who = projects
    dreadnought = _create(client, "dreadnought")
    response = client.post(
        "/api/cam/guitar/acoustic/preview", json={"style": "dreadnought", "project_id": dreadnought},
    )
    assert response.status_code == 422 and response.json()["detail"]["code"] == "NO_PROJECT_STARTING_GEOMETRY"
    project_id = _create(client)
    assert _preview(client, project_id, scale=0.5).json()["detail"]["code"] == "PROJECT_GEOMETRY_NOT_SCALED"
    mismatch = client.post("/api/cam/guitar/acoustic/preview", json={"style": "om", "project_id": project_id})
    assert mismatch.status_code == 422 and mismatch.json()["detail"]["code"] == "STYLE_MISMATCH"
    assert _preview(client, str(uuid.uuid4())).status_code == 404
    from app.auth.principal import Principal

    who["principal"] = Principal(user_id=str(uuid.uuid4()), roles={"user"}, email="o@example.com")
    assert _preview(client, project_id).status_code == 403
    who["principal"] = None
    assert _preview(client, project_id).status_code == 401


@pytest.fixture
def mould_review_body(projects):
    client, _store, _who = projects
    project_id = _create(client)
    response = _preview(client, project_id, include_mould_review=True)
    assert response.status_code == 200, response.text
    return response.json()


def test_project_mould_review_is_opt_in(projects) -> None:
    client, _store, _who = projects
    project_id = _create(client)
    assert "mould_review" not in _preview(client, project_id).json()


def test_project_mould_review_status_and_authority(mould_review_body) -> None:
    review = mould_review_body["mould_review"]
    assert review["status"] == "available"
    assert review["instrument_model_id"] == "j_45"
    assert review["operation"] == "mould_review" and review["emission_allowed"] is False
    assert review["source_revision"] == BRUNEL_V5_REVISION


def test_project_mould_review_cavity_matches_reference(mould_review_body) -> None:
    review = mould_review_body["mould_review"]
    cavity = mould_review_body["mold_cavity"]
    assert review["clearance_mm"] == cavity["clearance_mm"] == 0
    assert review["cavity_width_mm"] == cavity["width_mm"]
    assert review["cavity_length_mm"] == cavity["length_mm"]


def test_project_mould_review_reuses_the_existing_half_builder(mould_review_body) -> None:
    from app.instrument_geometry.body.j45_mould import HOLE_DIAMETER_MM, SIDES, build_half

    review = mould_review_body["mould_review"]
    assert review["hole_diameter_mm"] == HOLE_DIAMETER_MM
    assert len(SIDES) == len(review["halves"]) == 2
    resolved = resolve_brunel_v5()
    for side, half in zip(SIDES, review["halves"], strict=True):
        canonical = build_half(resolved, side)
        assert half["side"] == side
        assert half["part"] == [list(p) for p in canonical.part]
        assert half["cavity"] == [list(p) for p in canonical.cavity]
        assert half["holes"] == [list(p) for p in canonical.holes]


def test_project_mould_review_contains_no_program(mould_review_body) -> None:
    pending = [mould_review_body]
    forbidden = {"gcode", "nc", "nctext", "program", "toolpath", "toolpaths", "export", "exporturl", "downloadurl"}
    while pending:
        value = pending.pop()
        if isinstance(value, dict):
            assert forbidden.isdisjoint(key.casefold().replace("_", "").replace("-", "") for key in value)
            assert value.get("emission_allowed", False) is False
            pending.extend(value.values())
        elif isinstance(value, list):
            pending.extend(value)


def test_project_mould_review_pins_fixture_landmarks(mould_review_body) -> None:
    # Expected values are pinned to Brunel v5 and the recorded J5 section-B
    # fixture, not calculated by the builder under test. Review tolerance only.
    review = mould_review_body["mould_review"]
    assert review["clearance_mm"] == 0
    assert (review["cavity_width_mm"], review["cavity_length_mm"]) == pytest.approx((405.314, 511.175), abs=0.01)
    halves = {half["side"]: half for half in review["halves"]}
    assert len(review["halves"]) == 2 and set(halves) == {"bass", "treble"}
    for side, sign in (("bass", 1), ("treble", -1)):
        half = halves[side]
        assert min(sign * x for x, _ in half["part"]) == pytest.approx(0, abs=0.001)
        for xy in ((0, 0), (0, 511.175)):
            assert any(point == pytest.approx(xy, abs=0.02) for point in half["cavity"])
        assert len(half["holes"]) == 14
        for xy in ((0, -30), (0, 541.175), (sign * 51.873, 540.362), (sign * 51.799, -27.767)):
            assert any(point == pytest.approx(xy, abs=0.1) for point in half["holes"])


@pytest.mark.parametrize("mismatch", [{"revision": "different-drawing"}, {"vertices_mm": []}])
def test_mould_review_refuses_noncanonical_cavity_before_building(mismatch, monkeypatch) -> None:
    from app.generators.acoustic_j45_adapter import mould_review_for_project

    _, _, geometry = _seeded_geometry()
    geometry.mold_cavity.update(mismatch)
    monkeypatch.setattr("app.instrument_geometry.body.j45_mould.build_half", lambda *_: pytest.fail("unexpected build"))
    blocked = mould_review_for_project(geometry)
    assert blocked["status"] == "blocked" and blocked["emission_allowed"] is False
    assert "canonical drawing" in blocked["reason"] and "halves" not in blocked


def test_edited_project_mould_review_refuses_without_building_fixture(projects, monkeypatch) -> None:
    client, store, _who = projects
    project_id = _create(client)
    _record(store, project_id)["soundhole_center_y_mm"] = 150.0

    def must_not_build(*args, **kwargs):
        pytest.fail("Edited project must not use the fixed drawing fixture")

    monkeypatch.setattr("app.instrument_geometry.body.j45_mould.build_half", must_not_build)
    response = _preview(client, project_id, include_mould_review=True)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["geometry_source"]["status"] == "edited_from_drawing"
    assert body["mould_review"]["status"] == "blocked"
    assert body["mould_review"]["emission_allowed"] is False
    assert "halves" not in body["mould_review"]


def test_mould_review_cannot_be_unscoped_or_reassigned(projects, monkeypatch) -> None:
    from app.auth.principal import Principal

    client, _store, who = projects
    response = client.post("/api/cam/guitar/acoustic/preview",
                           json={"style": "j45", "include_mould_review": True})
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "MOULD_PROJECT_REQUIRED"
    project_id = _create(client)
    assert _preview(client, project_id, include_mould_review=True, scale=0.5).status_code == 422
    assert _preview(client, project_id, include_mould_review=True, style="om_000").status_code == 422
    monkeypatch.setattr("app.instrument_geometry.body.j45_mould.build_half", lambda *_: pytest.fail("unexpected build"))
    who["principal"] = Principal(user_id=str(uuid.uuid4()), roles={"user"}, email="nonowner@example.com")
    refused = _preview(client, project_id, include_mould_review=True)
    assert refused.status_code == 403 and "mould_review" not in refused.json()
    who["principal"] = None
    assert _preview(client, project_id, include_mould_review=True).status_code == 401
