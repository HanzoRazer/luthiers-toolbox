"""Project identity is a design binding, not permission to emit a program."""

import pytest

from app.generators.acoustic_j45_adapter import (
    emission_outline,
    starting_geometry_for_project,
)
from app.generators.body_generator import BodyGenerator
from app.instrument_geometry.body.j45_v5 import J45_STARTING_GEOMETRY_KEY
from app.instrument_geometry.datum import DatumContractError
from app.projects.model_seeding import create_design_state_from_model_id
from app.projects.service import parse_design_state, serialize_design_state


def _saved_j45():
    return serialize_design_state(create_design_state_from_model_id("j_45"))


def test_j45_round_trip_binds_to_the_same_design_geometry():
    saved = _saved_j45()
    assert saved["spec"]["model_id"] == "j_45"
    project = parse_design_state(saved)
    body = BodyGenerator.from_project(project)
    assert body.model_id == "j_45"
    outline = body.delegate.generate_outline()
    preview = starting_geometry_for_project(project)
    assert outline.points == preview.outline.points
    assert outline.soundhole_center == preview.outline.soundhole_center
    assert outline.soundhole_diameter_mm == preview.outline.soundhole_diameter_mm
    assert outline.evidence_class == "drawing"
    assert outline.provisional
    assert preview.mold_cavity["clearance_mm"] == 0.0
    with pytest.raises(DatumContractError):
        emission_outline(body.delegate)


def test_legacy_saved_project_keeps_preview_without_inferring_model():
    saved = _saved_j45()
    saved["schema_version"] = "1.1"
    del saved["spec"]["model_id"]
    project = parse_design_state(saved)
    assert starting_geometry_for_project(project).source["status"] == "drawing"
    with pytest.raises(ValueError, match="no spec.model_id"):
        BodyGenerator.from_project(project)


@pytest.mark.parametrize("model_id", ["j45", "martin_d28", "unknown"])
def test_style_alias_and_catalog_refs_are_not_project_identities(model_id):
    saved = _saved_j45()
    saved["spec"]["model_id"] = model_id
    with pytest.raises(ValueError, match="model_id"):
        parse_design_state(saved)


@pytest.mark.parametrize("mismatch", ["category", "style", "missing", "edited", "malformed"])
def test_dispatcher_refuses_mismatched_or_edited_geometry(mismatch):
    saved = _saved_j45()
    record = saved["custom_data"][J45_STARTING_GEOMETRY_KEY]
    if mismatch == "category":
        saved["instrument_type"] = "electric_guitar"
    elif mismatch == "style":
        saved["body_config"]["acoustic_body_style_id"] = "dreadnought"
    elif mismatch == "missing":
        saved["custom_data"] = None
    elif mismatch == "edited":
        record["soundhole_center_x_mm"] += 1
    else:
        record["soundhole_diameter_mm"] = "bad"
    project = parse_design_state(saved)
    if mismatch == "edited":
        assert starting_geometry_for_project(project).source["status"] == "edited_from_drawing"
    with pytest.raises(DatumContractError):
        BodyGenerator.from_project(project)


@pytest.mark.parametrize("model_id", ["dreadnought", "stratocaster"])
def test_other_models_keep_their_existing_seed_behavior(model_id):
    state = create_design_state_from_model_id(model_id)
    assert state.spec.model_id is None
    assert state.custom_data is None
