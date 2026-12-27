"""Project identity is a design binding, not permission to emit a program."""

import json
import uuid
from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app.generators.acoustic_j45_adapter import (
    canonical_j45_project_generator,
    emission_outline,
    mould_review_for_project,
    starting_geometry_for_project,
)
from app.generators.body_generator import BodyGenerator
from app.instrument_geometry.body.j45_v5 import J45_STARTING_GEOMETRY_KEY
from app.instrument_geometry.datum import DatumContractError
from app.projects.model_seeding import create_design_state_from_model_id
from app.projects.service import parse_design_state, serialize_design_state


def _saved_j45():
    return serialize_design_state(create_design_state_from_model_id("j_45"))


def _reload(saved):
    return serialize_design_state(parse_design_state(saved))


@pytest.fixture
def projects():
    """POST/PUT/GET project design-state against one in-memory store."""
    from app.auth.deps import get_current_principal, get_optional_principal
    from app.auth.principal import Principal
    from app.db.session import get_db
    from app.main import app

    principal = Principal(user_id=str(uuid.uuid4()), roles={"user"}, email="t@example.com")
    store: dict = {}

    def refresh(project, **_kwargs):
        if project.id is None:
            project.id = uuid.uuid4()
        project.data = json.loads(json.dumps(project.data))
        project.created_at = project.updated_at = datetime(2026, 12, 11, tzinfo=timezone.utc)
        project.archived_at = None
        store[project.id] = project

    db = MagicMock()
    db.refresh.side_effect = refresh
    db.get.side_effect = lambda _model, pid: store.get(pid)
    app.dependency_overrides[get_current_principal] = lambda: principal
    app.dependency_overrides[get_optional_principal] = lambda: principal
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as client:
        yield client, store
    app.dependency_overrides.clear()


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


@pytest.mark.parametrize("model_id", ["dreadnought", "stratocaster", "les_paul"])
def test_saved_non_j45_model_ids_survive_http_save_and_reload(projects, model_id):
    client, store = projects
    made = client.post("/api/projects", json={"name": model_id, "model_id": model_id})
    assert made.status_code == 201, made.text
    project_id = made.json()["project_id"]
    loaded = client.get(f"/api/projects/{project_id}/design-state")
    assert loaded.status_code == 200, loaded.text
    state = loaded.json()["design_state"]
    state["spec"]["model_id"] = model_id
    saved = client.put(
        f"/api/projects/{project_id}/design-state",
        json={"design_state": state, "commit_message": "persist legacy model id"},
    )
    assert saved.status_code == 200, saved.text
    reloaded = client.get(f"/api/projects/{project_id}/design-state")
    assert reloaded.status_code == 200, reloaded.text
    assert reloaded.json()["design_state"]["spec"]["model_id"] == model_id
    stored = store[uuid.UUID(project_id)].data
    assert stored["spec"]["model_id"] == model_id
    parse_design_state(stored)


@pytest.mark.parametrize("model_id", ["dreadnought", "stratocaster", "les_paul"])
def test_saved_non_j45_model_ids_reload(model_id):
    saved = serialize_design_state(create_design_state_from_model_id(model_id))
    saved["spec"]["model_id"] = model_id
    reloaded = _reload(saved)
    assert reloaded["spec"]["model_id"] == model_id
    project = parse_design_state(reloaded)
    assert project.spec.model_id == model_id
    try:
        body = BodyGenerator.from_project(project)
    except ValueError:
        return
    assert body.model_id != "j_45"


@pytest.mark.parametrize("model_id", ["j45", "j-45", "J_45", "martin_d28", "unknown"])
def test_aliases_cannot_reach_the_canonical_delegate(model_id):
    saved = _saved_j45()
    saved["spec"]["model_id"] = model_id
    project = parse_design_state(_reload(saved))
    assert project.spec.model_id == model_id
    with pytest.raises(DatumContractError, match="persisted j_45 slug"):
        canonical_j45_project_generator(project)
    try:
        body = BodyGenerator.from_project(project)
    except (ValueError, DatumContractError):
        return
    assert body.model_id != "j_45"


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


def test_edited_j45_previews_without_fixture_or_machining_authority():
    saved = _saved_j45()
    saved["custom_data"][J45_STARTING_GEOMETRY_KEY]["soundhole_center_x_mm"] += 1
    project = parse_design_state(_reload(saved))
    preview = starting_geometry_for_project(project)
    assert preview.source["status"] == "edited_from_drawing"
    assert preview.outline.points
    review = mould_review_for_project(preview)
    assert review["status"] == "blocked"
    assert review["emission_allowed"] is False
    assert preview.outline.provisional
    with pytest.raises(DatumContractError):
        BodyGenerator.from_project(project)


@pytest.mark.parametrize("model_id", ["dreadnought", "stratocaster"])
def test_other_models_keep_their_existing_seed_behavior(model_id):
    state = create_design_state_from_model_id(model_id)
    assert state.spec.model_id is None
    assert state.custom_data is None
