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
    assert resolve_brunel_v5().soundhole.center[1] == pytest.approx(6.0 * 25.4)


def test_drawing_v5_still_refuses_gcode() -> None:
    generator = AcousticBodyGenerator.from_style("j45", resolved_j45=resolve_brunel_v5())
    with pytest.raises(DatumContractError) as caught:
        generator.generate_perimeter_gcode()
    assert caught.value.code == "provisional_evidence"


def test_legacy_unscoped_preview_is_still_the_chord_outline(client) -> None:
    legacy = client.post("/api/cam/guitar/acoustic/preview", json={"style": "j45", "scale": 1.0})
    assert legacy.status_code == 200, legacy.text
    body = legacy.json()
    assert body["point_count"] == 30
    assert body["provisional"] is True
    assert "vertex_count" not in body
    assert body["soundhole"]["diameter_mm"] == pytest.approx(101.6)
