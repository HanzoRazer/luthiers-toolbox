"""CONTAIN-19: eighteen ungoverned G-code routes are refused before generation.

Owner order 2026-12-09, by the RSRA-001-LTB audit's tiers: the inventory's
sixteen LIVE_UNGOVERNED routes (WO-0) and the three emitters no inventory finds
(Tier D: vcarve/production, binding/channel, binding/purfling), plus
/api/cam/rosette/post-gcode (handoff amendment A2). Eighteen are blocked with the
generator-readiness gate (same pattern as #514 and #524): BLOCKED where a defect
was witnessed in the output or response (15), REVIEW_REQUIRED where none was but
evidence of safety is absent (3; owner ruling on #544, superseding amendment A3).
Two stay open, each guarded here by a test that fails if it ever returns a
program: /api/cam/fret_slots/preview (owner order) and /api/saw/compare/toolpaths
(audit Tier C, "do not disable", ruling 5).

1. Registry. Every route has a BLOCKED or REVIEW_REQUIRED record; both stop emission.
2. Refusal. Each route answers 409 with this order's detail, carries no program,
   says nothing about pocket clearing (handoff D13), and never reaches what its
   handler calls first. The bodies are the routes' own OpenAPI examples (D16),
   schema-valid, so a 422 cannot stand in for the refusal.
3. Non-vacuity. With a permitting record the same request gets past the gate.
4. Kept open. The two open routes answer without the gate and hold no program.
5. Inventory. The fifteen inventory-detected routes are FAIL_CLOSED by readiness
   before generation; only the two open routes stay LIVE_UNGOVERNED.
"""
from __future__ import annotations

import importlib
import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app.cam.generator_readiness as readiness
from app.cam.generator_readiness import (
    GENERATOR_READINESS,
    GeneratorReadiness,
    GeneratorReadinessRecord,
)
from app.cam.generator_readiness_contain import BLOCKED_KEYS, CONTAIN_ROUTE_KEYS
from app.main import app
from _output_sweep import base_request

TESTS = Path(__file__).resolve().parent
INVENTORY = TESTS.parent / "governance" / "manufacturing_output_inventory.json"
_SPEC = app.openapi()


def _example(path: str) -> dict:
    """The route's own OpenAPI request example (open item 64, handoff D16)."""
    request, why = base_request(_SPEC, path)
    assert request is not None, f"{path}: {why}"
    return request["json"]


OUTLINE = [{"x": 0.0, "y": 0.0}, {"x": 100.0, "y": 0.0}, {"x": 100.0, "y": 60.0}, {"x": 0.0, "y": 60.0}]
GCODE = "G21\nG90\nG0 Z5\nM3 S12000\nG1 Z-1 F200\nG1 X50 F600\nG0 Z5\nM5\nM30\n"
GEOMETRY = {"units": "mm", "paths": [{"type": "line", "x1": 0, "y1": 0, "x2": 50, "y2": 0}]}

#: route key -> (path, json body, [(module, attribute) the handler reaches first after the gate])
ROUTES = {
    "geometry_export_gcode_ungoverned": (
        "/api/geometry/export_gcode", {"gcode": GCODE, "post_id": "GRBL"},
        [("app.routers.geometry.export_router", "_load_posts")],
    ),
    "geometry_export_bundle": (
        "/api/geometry/export_bundle", {"geometry": GEOMETRY, "gcode": GCODE, "post_id": "GRBL"},
        [("app.routers.geometry.bundle_router", "scale_geom_units"),
         ("app.routers.geometry.bundle_router", "export_dxf"),
         ("app.routers.geometry.bundle_router", "export_gcode")],
    ),
    "geometry_export_bundle_multi": (
        "/api/geometry/export_bundle_multi", {"geometry": GEOMETRY, "gcode": GCODE, "post_ids": ["GRBL"]},
        [("app.routers.geometry.bundle_router", "scale_geom_units"),
         ("app.routers.geometry.bundle_router", "export_dxf"),
         ("app.routers.geometry.bundle_router", "export_gcode")],
    ),
    "radius_dish_generate_gcode": (
        "/api/acoustics/radius-dish/generate-gcode", {"radius_ft": 25.0},
        [("app.routers.radius_dish_router", "generate_radius_dish_gcode")],
    ),
    "rmos_toolpaths": (
        "/api/rmos/toolpaths",
        {"design": {"outer_diameter_mm": 100.0, "inner_diameter_mm": 85.0, "ring_params": []}},
        [("app.rmos.api_routes", "generate_toolpaths_for_design")],
    ),
    "saw_batch_toolpaths_from_decision": (
        "/api/saw/batch/toolpaths/from-decision", {"batch_decision_artifact_id": "contain-19-test"},
        [("app.saw_lab.saw_lab_toolpaths_from_decision_service", "generate_toolpaths_from_decision")],
    ),
    "cam_post_v155": (
        "/api/cam/post/post_v155", _example("/api/cam/post/post_v155"),
        [("app.routers.cam_post_v155_router", "_load_preset")],
    ),
    # The probe handlers build their programs inline: nothing to spy on (see below).
    "v1_machines_probe_surface": (
        "/api/v1/machines/probe/surface", _example("/api/v1/machines/probe/surface"), [],
    ),
    "v1_machines_probe_corner": (
        "/api/v1/machines/probe/corner", _example("/api/v1/machines/probe/corner"), [],
    ),
    "drilling_gcode": (
        "/api/cam/drilling/gcode", _example("/api/cam/drilling/gcode"),
        [("app.cam.routers.drilling.drill_modal_router", "spec_from_modal")],
    ),
    "bridge_floyd_rose": (
        "/api/cam/bridge/floyd-rose", _example("/api/cam/bridge/floyd-rose"),
        [("app.routers.bridge_presets_router", "floyd_rose_bridge_preset"),
         ("app.routers.bridge_presets_router", "floyd_rose_routing_gcode")],
    ),
    "retract_apply": (
        "/api/cam/retract/apply", _example("/api/cam/retract/apply"),
        [("app.routers.retract.retract_apply_router", "RetractConfig")],
    ),
    "retract_lead_in": (
        "/api/cam/retract/lead_in", _example("/api/cam/retract/lead_in"),
        [("app.routers.retract.retract_apply_router", "LeadInConfig")],
    ),
    "v1_dxf_cam_gcode": (
        "/api/v1/dxf/cam/gcode", _example("/api/v1/dxf/cam/gcode"),
        [("app.rmos.posts.base", "get_dialect_config")],
    ),
    "rosette_post_gcode": (
        "/api/cam/rosette/post-gcode", _example("/api/cam/rosette/post-gcode"),
        [("app.cam.routers.rosette.rosette_toolpath_router", "compute_feasibility_internal")],
    ),
    "vcarve_production_gcode": (
        "/api/cam/vcarve/production/gcode", {"paths": [{"points": OUTLINE + OUTLINE[:1]}]},
        [("app.cam.routers.vcarve.production_router", "MLPath")],
    ),
    "binding_channel_gcode": (
        "/api/cam/binding/channel/gcode", {"body_outline": OUTLINE},
        [("app.cam.routers.binding.binding_router", "BindingConfig")],
    ),
    "binding_purfling_gcode": (
        "/api/cam/binding/purfling/gcode", {"body_outline": OUTLINE},
        [("app.cam.routers.binding.binding_router", "PurflingConfig")],
    ),
}
TIER_D = {"vcarve_production_gcode", "binding_channel_gcode", "binding_purfling_gcode"}
KEPT_OPEN = {"/api/cam/fret_slots/preview", "/api/saw/compare/toolpaths"}

# A G or M word at a line start, ended by space, line end or the next word
# (so a thread size such as 'M7x0.5' in the Floyd Rose spec does not count).
GCODE_WORD = re.compile(r"(?m)^\s*(?:N\d+\s+)?[GM]\d+(?:\.\d+)?(?=\s|$|[A-Z(;])")


def _strings(node):
    if isinstance(node, dict):
        for value in node.values():
            yield from _strings(value)
    elif isinstance(node, list):
        for value in node:
            yield from _strings(value)
    elif isinstance(node, str):
        yield node


def _program_strings(payload) -> list:
    """Every string in a JSON payload that has a line opening with a G or M word."""
    return [s for s in _strings(payload) if GCODE_WORD.search(s)]


@pytest.fixture
def client():
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture
def spies(monkeypatch):
    """Replace what a handler reaches first after its gate; record any call."""
    calls: list[str] = []

    def install(targets):
        for module_name, attr in targets:
            module = importlib.import_module(module_name)
            assert hasattr(module, attr), f"{module_name}.{attr} is gone; update the spy target"

            def spy(*args, _name=f"{module_name}.{attr}", **kwargs):
                calls.append(_name)
                raise RuntimeError(f"spy reached: {_name}")

            monkeypatch.setattr(module, attr, spy)
        return calls

    return install


def _permit(monkeypatch, key):
    permitting = dict(readiness.GENERATOR_READINESS)
    permitting[key] = GeneratorReadinessRecord(
        route=key,
        readiness=GeneratorReadiness.GOVERNED_BY_ASSET_AUTHORITY,
        reason="test only",
        exit_condition="test only",
    )
    monkeypatch.setattr(readiness, "GENERATOR_READINESS", permitting)


# ----------------------------------------------------------------- registry

def test_every_contained_route_has_a_record_that_stops_emission():
    assert CONTAIN_ROUTE_KEYS == set(ROUTES)
    assert len(ROUTES) == 18
    assert CONTAIN_ROUTE_KEYS - BLOCKED_KEYS == {
        "binding_channel_gcode", "binding_purfling_gcode", "v1_machines_probe_surface",
    }
    assert len(BLOCKED_KEYS) == 15 and BLOCKED_KEYS <= CONTAIN_ROUTE_KEYS
    for key in CONTAIN_ROUTE_KEYS:
        record = GENERATOR_READINESS[key]
        want = GeneratorReadiness.BLOCKED if key in BLOCKED_KEYS else GeneratorReadiness.REVIEW_REQUIRED
        assert record.readiness is want, key
        assert not record.permits_emission, key
        assert record.exit_condition and record.evidence, key


# ----------------------------------------------------------------- refusal

@pytest.mark.parametrize("key", sorted(ROUTES))
def test_route_refuses_with_409_and_no_program(client, spies, key):
    path, body, targets = ROUTES[key]
    calls = spies(targets)
    response = client.post(path, json=body)
    assert response.status_code == 409, f"{key}: {response.status_code} {response.text[:300]}"
    detail = response.json()["detail"]
    assert detail["reason"] == "GCODE_ROUTE_NOT_GOVERNED"
    assert detail["order_id"] == "CONTAIN-19"
    assert detail["readiness"]["code"] == "GENERATOR_READINESS_BLOCKED"
    assert detail["readiness"]["route"] == key
    want = "BLOCKED" if key in BLOCKED_KEYS else "REVIEW_REQUIRED"
    assert detail["readiness"]["generator_readiness"] == want
    # Handoff D13: a containment refusal never claims to be about pocket clearing.
    assert "pocket" not in response.text.lower(), response.text[:300]
    assert _program_strings(response.json()) == []
    assert "X-GCode-SHA256" not in response.headers
    assert calls == [], f"{key} reached {calls} before refusing"


# ----------------------------------------------------------------- non-vacuity

# A spy that raises yields a bare 500 without the request-id header.
@pytest.mark.allow_missing_request_id
@pytest.mark.parametrize("key", sorted(ROUTES))
def test_gate_is_what_stops_the_route(client, spies, monkeypatch, key):
    """With a permitting record the same request gets past the gate."""
    path, body, targets = ROUTES[key]
    calls = spies(targets)
    _permit(monkeypatch, key)
    response = client.post(path, json=body)
    assert "GCODE_ROUTE_NOT_GOVERNED" not in response.text, key
    assert calls or response.status_code != 409, (
        f"{key}: still refused with the gate open -- the gate is not what stops it"
    )


@pytest.mark.parametrize("key, marker", [
    ("v1_machines_probe_surface", "G38.2"),
    ("v1_machines_probe_corner", "G38.2"),
    ("v1_dxf_cam_gcode", "G21"),
])
def test_open_gate_returns_the_inline_program(client, monkeypatch, key, marker):
    """Handlers that build the program inline: with the gate open they emit."""
    path, body, _ = ROUTES[key]
    _permit(monkeypatch, key)
    response = client.post(path, json=body)
    assert response.status_code == 200, response.text[:300]
    assert marker in response.json()["data"]["gcode"]


def test_floyd_rose_design_spec_stays_open_without_gcode(client):
    """Only the program is gated: the bridge specification still answers."""
    response = client.post("/api/cam/bridge/floyd-rose", json={"generate_gcode": False})
    assert response.status_code == 200, response.text[:300]
    assert response.json()["gcode"] is None
    assert response.json()["preset"]
    assert _program_strings(response.json()) == []


# ----------------------------------------------------------------- kept open

@pytest.mark.parametrize("mode", ["standard", "fan_fret"])
def test_fret_slots_preview_stays_open_and_never_returns_a_program(client, mode):
    """Owner order: fret_slots/preview stays open. It returns a canonical toolpath
    for preview; no string anywhere in the response may read as G-code."""
    response = client.post("/api/cam/fret_slots/preview", json={"model_id": "stratocaster", "mode": mode})
    assert response.status_code == 200, response.text[:300]
    body = response.json()
    assert body["status"] == "preview"
    assert "canonical_toolpath" in body
    assert _program_strings(body) == []
    assert "X-GCode-SHA256" not in response.headers


def test_saw_compare_toolpaths_stays_open_and_never_returns_a_program(client):
    """Audit Tier C (ruling 5): saw compare/toolpaths stays open. Its response
    model carries ids and a status only, and FastAPI filters to it; a program
    would need a new field, which fails here."""
    from app.saw_lab.schemas_compare import SawDecisionToolpathsResponse

    assert set(SawDecisionToolpathsResponse.model_fields) == {
        "toolpaths_artifact_id", "decision_artifact_id", "parent_batch_artifact_id",
        "selected_child_artifact_id", "status",
    }
    response = client.post("/api/saw/compare/toolpaths", json={"decision_artifact_id": "contain-19-test"})
    assert response.status_code == 200, response.text[:300]
    assert "GCODE_ROUTE_NOT_GOVERNED" not in response.text
    assert _program_strings(response.json()) == []


# ----------------------------------------------------------------- inventory

def test_inventory_rows_are_fail_closed_by_readiness_and_only_two_stay_live():
    rows = json.loads(INVENTORY.read_text(encoding="utf-8"))["rows"]
    by_path = {row["path"]: row for row in rows if row["method"] == "POST"}
    for key, (path, _, _) in ROUTES.items():
        row = by_path.get(path)
        assert row is not None, f"{path} is not in the inventory"
        assert row["authority_layer"] == "readiness", path
        assert row["authority_key"] == key, path
        assert row["authority_order"] == "before_generation", path
        if key in TIER_D:
            # Open item 65: the inventory still does not see these as emitters.
            assert row["classification"] == "UNEXAMINED", path
            continue
        assert row["classification"] in {"CONFIRMED_EMITTER", "CONFIRMED_DELEGATE"}, path
        assert row["containment"] == "FAIL_CLOSED", path
    live = {row["path"] for row in rows if row["containment"] == "LIVE_UNGOVERNED"}
    assert live == KEPT_OPEN
