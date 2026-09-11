"""ORDER-P1-R4A — fail-closed resolution contract (INV-037 Phase 1, program R4a).

Pins the owner's rule (2026-09-11):
  explicit unknown value            -> structured 4xx (never 200 with geometry, never 500)
  omitted value, no contracted default -> 422 (Appendix B: 0 contracted defaults)
and the known-id outputs that must stay unchanged.

Appendix A (42 parameters) and Appendix B (34 in-scope fields) are the order's tables.
Golden hashes in tests/golden/r4a_known_id_outputs.json were captured at origin/main 0679dbf6.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.auth.deps import get_current_principal
from app.auth.principal import Principal
from app.db.session import get_db

client = TestClient(app, raise_server_exceptions=False)

UNKNOWN = "zz_not_an_instrument"
_UID = str(uuid.uuid4())
PROJECT_ID = "00000000-0000-0000-0000-000000000037"
GOLDEN = json.loads((Path(__file__).parent / "golden" / "r4a_known_id_outputs.json").read_text(encoding="utf-8"))


class _Project:
    """Synthetic CAM-ready project for the project-driven routes (auth + DB stubbed)."""
    id = uuid.UUID(PROJECT_ID)
    owner_id = _UID
    archived_at = None
    name = "r4a-contract"
    data = {
        "instrument_type": "electric_guitar",
        "manufacturing_state": {"status": "design_complete"},
        "body_config": {"stock_thickness_mm": 44.45},
        "spec": {"scale_length_mm": 628.65, "fret_count": 22, "string_count": 6, "nut_width_mm": 43.0,
                 "heel_width_mm": 56.0, "neck_angle_degrees": 4.0},
    }


class _DB:
    def get(self, model, pid):
        return _Project()


@pytest.fixture
def authed():
    app.dependency_overrides[get_current_principal] = lambda: Principal(user_id=_UID, roles={"user"})
    app.dependency_overrides[get_db] = lambda: _DB()
    try:
        yield
    finally:
        app.dependency_overrides.pop(get_current_principal, None)
        app.dependency_overrides.pop(get_db, None)


def _sha(text: str) -> str:
    # G-code headers carry a generation timestamp ("%Y-%m-%d %H:%M"); it is not geometry
    text = re.sub(r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(:\d{2})?", "<TS>", text)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]  # golden stores a 16-hex prefix


HS_OUTLINE = "M 60 300 L 140 300 L 150 20 L 50 20 Z"
SPIRAL = {
    "upper": {"center_x_mm": -88.0, "center_y_mm": -62.0, "start_radius_mm": 10.0, "growth_rate_k": 0.18,
              "turns": 1.1, "slot_width_mm": 14.0, "rotation_deg": 270.0},
    "lower": {"center_x_mm": 78.0, "center_y_mm": 112.0, "start_radius_mm": 10.0, "growth_rate_k": 0.18,
              "turns": 1.1, "slot_width_mm": 14.0, "rotation_deg": 90.0},
}
BOE = {"units": "mm", "outer": {"id": "outer", "role": "body_outline", "closed": True, "winding": "ccw",
                                "points": [[0, 0], [300, 0], [300, 450], [0, 450]]},
       "voids": [], "metadata": {"name": "r4a"}}
SIDE = {"species": "mahogany_honduran", "side_thickness_mm": 2.2, "waist_radius_mm": 60.0}
U = UNKNOWN

# (appendix-A #, method, url, json body, query params, needs auth)
APPENDIX_A = [
    (1, "POST", "/api/cam/bridge/floyd-rose", {"body_depth_variant": U}, None, False),
    (2, "POST", "/api/cam/fret_slots/preview", {"model_id": U, "fret_count": 22}, None, False),
    (3, "POST", f"/api/cam/guitar/{U}/neck/gcode", None, {"project_id": PROJECT_ID}, True),
    (4, "POST", "/api/cam/guitar/stratocaster/neck/gcode", None, {"project_id": PROJECT_ID, "preset": U}, True),
    (5, "POST", "/api/export/headstock-dxf", {"outline_path": HS_OUTLINE, "pitch": {"style": U}}, None, False),
    (6, "POST", "/api/export/body-outline",
     {"geometry": BOE, "ibg_context": {"session_id": "s", "confidence": 0.9, "dimensions": {},
                                       "instrument_spec": U}}, None, False),
    (7, "POST", "/api/instrument/soundhole", {"body_style": U, "body_length_mm": 500.0}, None, False),
    (8, "POST", "/api/neck/gcode/generate", {"preset": U, "headstock_style": "paddle"}, None, False),
    (9, "POST", "/api/neck/gcode/generate", {"preset": "gibson_50s", "headstock_style": U}, None, False),
    (10, "POST", "/api/neck/gcode/download", {"preset": U, "headstock_style": "paddle"}, None, False),
    (11, "POST", "/api/neck/gcode/download", {"preset": "gibson_50s", "headstock_style": U}, None, False),
    (12, "POST", "/api/neck/break-angle", {"headstock_type": U}, None, False),
    (13, "POST", "/api/headstock/transition/gcode", {"headstock_type": U}, None, False),
    (14, "POST", "/api/headstock/transition/analysis", {"headstock_type": U}, None, False),
    (15, "GET", "/api/music/temperament/resolve", None, {"instrument_type": U}, False),
    (16, "GET", "/api/music/temperament/resolve", None, {"instrument_type": "guitar", "model_id": U}, False),
    (17, "POST", "/api/instruments/guitar/electric-body/generate", {"style": U}, None, False),
    (18, "GET", f"/api/instruments/guitar/electric-body/styles/{U}", None, None, False),
    (19, "GET", f"/api/instruments/guitar/electric-body/styles/{U}/svg", None, None, False),
    (20, "GET", "/api/instruments/smart-guitar/dxf", None, {"version": U}, False),
    (21, "POST", "/api/instrument/nut-slots", {"preset_name": U}, None, False),
    (22, "POST", "/api/instrument/side-bending", dict(SIDE, instrument_type=U), None, False),
    (23, "POST", "/api/instrument/side-thickness", {"species": "mahogany_honduran", "instrument_type": U}, None, False),
    (24, "POST", "/api/instrument/blocks", {"body_style": U}, None, False),
    (25, "POST", "/api/instrument/soundhole", {"body_style": U, "body_length_mm": 500.0, "soundhole_type": "spiral"},
     None, False),
    (26, "POST", "/api/instrument/soundhole/spiral/geometry", dict(SPIRAL, body_type=U), None, False),
    (27, "POST", "/api/instrument/soundhole/spiral/dxf", dict(SPIRAL, body_type=U), None, False),
    (28, "POST", "/api/instrument/electronics-layout", {"body_style": U}, None, False),
    (29, "POST", "/api/instrument/electronics-layout/pickup-cavity", {"pickup_type": "humbucker", "body_style": U},
     None, False),
    (30, "POST", "/api/instrument/electronics-layout/control-layout", {"body_style": U}, None, False),
    (31, "POST", "/api/instrument/kerfing", {"side_depth_mm": 100.0, "body_style": U}, None, False),
    (32, "POST", "/api/v1/instrument/neck-profile", {"scale_length_mm": 647.7, "profile_shape": U}, None, False),
    (33, "GET", f"/api/cam/bridge/electric/{U}", None, None, False),
    (34, "GET", "/api/cam/guitar/flying_v/spec", None, {"variant": U}, False),
    (35, "POST", "/api/cam/guitar/flying_v/toolpath/control_cavity", None, {"variant": U}, False),
    (36, "POST", "/api/cam/guitar/flying_v/toolpath/neck_pocket", None, {"variant": U}, False),
    (37, "POST", "/api/cam/guitar/flying_v/toolpath/pickup", None, {"variant": U}, False),
    (38, "POST", "/api/cam/guitar/flying_v/body/gcode", None,
     {"project_id": PROJECT_ID, "operations": "all", "variant": U}, True),
    (39, "POST", "/api/art-studio/bracing/back", {"body_style": U}, None, False),
    (40, "POST", "/api/headstock/transition/dxf", {"headstock_type": U}, None, False),
    (41, "POST", "/api/instrument/bridge", {"body_style": U, "scale_length_mm": 645.16}, None, False),
    (42, "POST", "/api/instrument/build-sequence", {"preset": U}, None, False),
]


def _call(method, url, body, params):
    return client.request(method, url, json=body, params=params)


@pytest.mark.parametrize("row", APPENDIX_A, ids=[f"A{r[0]:02d}" for r in APPENDIX_A])
def test_appendix_a_explicit_unknown_is_structured_4xx(row, request):
    """Explicit unknown -> 4xx with a structured body echoing the value; never 200, never 500."""
    _n, method, url, body, params, auth = row
    if auth:
        request.getfixturevalue("authed")
    r = _call(method, url, body, params)
    assert 400 <= r.status_code < 500, (r.status_code, r.text[:300])
    payload = r.json()
    assert "detail" in payload
    assert UNKNOWN in r.text


def test_appendix_a_covers_42_parameters():
    assert [r[0] for r in APPENDIX_A] == list(range(1, 43))


# ---------------------------------------------------------------- Appendix B: REQUIRED fields
# (appendix-B #, method, url, json body WITHOUT the field, query WITHOUT the field, error loc, needs auth)
APPENDIX_B_REQUIRED = [
    (2, "GET", "/api/cam/guitar/flying_v/spec", None, {}, ["query", "variant"], False),
    (3, "POST", "/api/cam/guitar/flying_v/toolpath/control_cavity", None, {}, ["query", "variant"], False),
    (4, "POST", "/api/cam/guitar/flying_v/toolpath/neck_pocket", None, {}, ["query", "variant"], False),
    (5, "POST", "/api/cam/guitar/flying_v/toolpath/pickup", None, {}, ["query", "variant"], False),
    (6, "POST", "/api/cam/guitar/flying_v/body/gcode", None, {"project_id": PROJECT_ID, "operations": "all"},
     ["query", "variant"], True),
    (7, "POST", "/api/cam/guitar/acoustic/preview", {}, None, ["body", "style"], False),
    (8, "POST", "/api/cam/headstock/inlay/generate", {}, None, ["body", "style"], False),
    (9, "POST", "/api/export/headstock-dxf", {"outline_path": HS_OUTLINE, "pitch": {"angle_deg": 14.0}}, None,
     ["body", "pitch", "style"], False),
    (10, "POST", "/api/export/headstock-dxf/preview", {"outline_path": HS_OUTLINE, "pitch": {"angle_deg": 14.0}},
     None, ["body", "pitch", "style"], False),
    (11, "POST", "/api/art-studio/bracing/back", {}, None, ["body", "body_style"], False),
    (13, "POST", "/api/neck/generate/stratocaster", {}, None, ["body", "variant"], False),
    (14, "POST", "/api/neck/generate/telecaster", {}, None, ["body", "variant"], False),
    (15, "GET", "/api/music/temperament/resolve", None, {}, ["query", "instrument_type"], False),
    (18, "POST", "/api/instruments/guitar/electric-body/generate", {}, None, ["body", "style"], False),
    (19, "POST", "/api/instrument/side-bending", dict(SIDE), None, ["body", "instrument_type"], False),
    (20, "POST", "/api/instrument/blocks", {}, None, ["body", "body_style"], False),
    (21, "POST", "/api/instrument/soundhole/spiral/geometry", dict(SPIRAL), None, ["body", "body_type"], False),
    (22, "POST", "/api/instrument/soundhole/spiral/dxf", dict(SPIRAL), None, ["body", "body_type"], False),
    (23, "POST", "/api/instrument/soundhole/spiral/validate", dict(SPIRAL), None, ["body", "body_type"], False),
    (24, "POST", "/api/instrument/electronics-layout",
     {"body_style": "les_paul", "pickups": [{"pickup_type": "humbucker"}]}, None,
     ["body", "pickups", 0, "body_style"], False),
    (25, "POST", "/api/instrument/electronics-layout", {}, None, ["body", "body_style"], False),
    (26, "POST", "/api/instrument/electronics-layout/pickup-cavity", {"pickup_type": "humbucker"}, None,
     ["body", "body_style"], False),
    (27, "POST", "/api/instrument/electronics-layout/control-layout", {}, None, ["body", "body_style"], False),
    (28, "POST", "/api/v1/instrument/body-geometry", {}, None, ["body", "body_style"], False),
    (29, "POST", "/api/v1/art/inlay/generate", {}, None, ["body", "style"], False),
    (31, "POST", "/api/cam/bridge/floyd-rose", {}, None, ["body", "body_depth_variant"], False),
    (32, "POST", "/api/neck/gcode/generate", {"preset": "gibson_50s"}, None, ["body", "headstock_style"], False),
    (33, "POST", "/api/neck/gcode/download", {"preset": "gibson_50s"}, None, ["body", "headstock_style"], False),
    (34, "POST", "/api/neck/break-angle", {}, None, ["body", "headstock_type"], False),
    (35, "POST", "/api/headstock/transition/gcode", {}, None, ["body", "headstock_type"], False),
    (36, "POST", "/api/headstock/transition/analysis", {}, None, ["body", "headstock_type"], False),
    (37, "GET", "/api/instruments/smart-guitar/dxf", None, {}, ["query", "version"], False),
    (38, "POST", "/api/v1/instrument/neck-profile", {"scale_length_mm": 647.7}, None, ["body", "profile_shape"],
     False),
    (39, "POST", "/api/cam/fret_slots/preview", {"model_id": "benedetto_17"}, None, ["body", "fret_count"], False),
]


def _missing_locs(r):
    return [e.get("loc") for e in r.json().get("detail", []) if isinstance(e, dict) and e.get("type") == "missing"]


@pytest.mark.parametrize("row", APPENDIX_B_REQUIRED, ids=[f"B{r[0]:02d}" for r in APPENDIX_B_REQUIRED])
def test_appendix_b_required_field_omitted_is_422(row, request):
    """Appendix B marks 34 in-scope fields REQUIRED (0 contracted defaults): omission -> 422 naming the field."""
    _n, method, url, body, params, loc, auth = row
    if auth:
        request.getfixturevalue("authed")
    r = _call(method, url, body, params)
    assert r.status_code == 422, (r.status_code, r.text[:300])
    assert loc in _missing_locs(r), r.text[:500]


def test_appendix_b_covers_34_in_scope_fields():
    assert len(APPENDIX_B_REQUIRED) == 34
    assert sorted(r[0] for r in APPENDIX_B_REQUIRED) == [n for n in range(1, 40) if n not in (1, 12, 16, 17, 30)]


# Appendix B rows 1, 12, 16, 17, 30 are OUT of scope: their schema defaults stay unchanged.
APPENDIX_B_OUT = [
    (1, "/api/vision/analyze-generated", "post", "instrument_type", "auto"),
    (12, "/api/instruments/guitar/headstock-inlay/generate-prompt", "post", "style", "les_paul"),
    (16, "/api/projects", "post", "instrument_type", "acoustic_guitar"),
    (17, "/api/business/pricing/calculate", "post", "instrument_type", "acoustic_dreadnought"),
    (30, "/api/v1/jobs/create", "post", "instrument_type", "guitar"),
]


def _openapi_default(spec, path, method, field):
    op = spec["paths"][path][method]
    for p in op.get("parameters", []):
        if p["name"] == field:
            return p.get("schema", {}).get("default")
    for content in op.get("requestBody", {}).get("content", {}).values():
        sch = content["schema"]
        if "$ref" in sch:
            sch = spec["components"]["schemas"][sch["$ref"].split("/")[-1]]
        prop = sch.get("properties", {}).get(field)
        if prop is not None:
            return prop.get("default")
    raise AssertionError(f"{field} not found on {method.upper()} {path}")


@pytest.mark.parametrize("row", APPENDIX_B_OUT, ids=[f"B{r[0]:02d}" for r in APPENDIX_B_OUT])
def test_appendix_b_out_of_scope_defaults_unchanged(row):
    _n, path, method, field, default = row
    assert _openapi_default(app.openapi(), path, method, field) == default


# ---------------------------------------------------------------- omitted fields with no schema default
def test_cam_neck_gcode_preset_omitted_uses_project_dimensions(authed):
    """Omitting preset means 'facet not applied': the project's own neck dimensions are used (stays optional)."""
    r = client.post("/api/cam/guitar/stratocaster/neck/gcode", params={"project_id": PROJECT_ID})
    assert r.status_code == 200, r.text[:300]
    assert '(Scale: 24.75")' in r.text  # 628.65 mm project scale


@pytest.mark.parametrize("route", ["generate", "download"])
def test_neck_gcode_preset_omitted_is_422(route):
    """Omitting preset made /api/neck/gcode substitute a default neck: it is a REQUIRED selection."""
    r = client.post(f"/api/neck/gcode/{route}", json={"headstock_style": "paddle"})
    assert r.status_code == 422
    assert ["body", "preset"] in _missing_locs(r)


def test_electronics_layout_unknown_pickup_body_style_is_422():
    """Every explicit pickups[].body_style must resolve (no 'default' layout substituted)."""
    r = client.post("/api/instrument/electronics-layout",
                    json={"body_style": "les_paul", "pickups": [{"pickup_type": "humbucker", "body_style": UNKNOWN}]})
    assert r.status_code == 422
    assert UNKNOWN in r.text


def test_nut_slots_without_string_set_or_preset_is_422():
    """Omitting preset_name (and string_set) made the route substitute light_acoustic_012: now REQUIRED."""
    r = client.post("/api/instrument/nut-slots", json={})
    assert r.status_code == 422
    assert "string_set or preset_name" in r.text


def test_nut_slots_custom_string_set_needs_no_preset():
    r = client.post("/api/instrument/nut-slots", json={"string_set": [{"name": "E", "gauge_inch": 0.010}]})
    assert r.status_code == 200
    assert len(r.json()["slots"]) == 1


def test_temperament_model_id_omitted_means_no_override():
    """Omitting model_id means 'no model override' (facet not applied): stays optional."""
    r = client.get("/api/music/temperament/resolve", params={"instrument_type": "bass"})
    assert r.status_code == 200
    resolved = r.json()["resolved"]
    assert resolved["model_id"] is None
    assert resolved["scale_length_mm"] == 863.6


# ---------------------------------------------------------------- loader consistency
def test_every_listed_model_id_loads():
    from app.instrument_geometry import list_available_model_ids, load_model_spec

    ids = list_available_model_ids()
    assert ids, "listing is empty"
    assert len(ids) == len(set(ids)), "listing has duplicates"
    for model_id in ids:
        assert load_model_spec(model_id).model_id == model_id


def test_listing_does_not_advertise_unloadable_presets():
    from app.instrument_geometry import list_available_model_ids

    ids = list_available_model_ids()
    assert "benedetto_17" in ids
    for never_loads in ("acoustic_00", "cuatro_puertorriqueno", "gibson_l0", "melody_maker", "om_acoustic"):
        assert never_loads not in ids


# ---------------------------------------------------------------- fret-slot preview contract
def test_fret_slot_preview_refuses_client_scale():
    """extra='forbid': a client-sent scale_length_mm is refused, not silently dropped."""
    r = client.post("/api/cam/fret_slots/preview",
                    json={"model_id": "benedetto_17", "fret_count": 22, "scale_length_mm": 628.65})
    assert r.status_code == 422
    assert "scale_length_mm" in r.text


def test_fret_slot_preview_unknown_model_names_available_ids():
    r = client.post("/api/cam/fret_slots/preview", json={"model_id": "strat_25_5", "fret_count": 22})
    assert r.status_code == 422
    assert r.json()["detail"] == "Unknown model_id: 'strat_25_5'. Available: ['benedetto_17']"


# ---------------------------------------------------------------- golden: known ids unchanged
def test_golden_benedetto_17_fret_slot_positions():
    r = client.post("/api/cam/fret_slots/preview", json={"model_id": "benedetto_17", "fret_count": 22})
    assert r.status_code == 200
    positions = [round(s["positionMm"], 3) for s in r.json()["slots"]]
    assert positions[11] == 323.850
    assert positions == GOLDEN["fret_slots"]["benedetto_17"]
    assert r.json()["messages"] == []


@pytest.mark.parametrize("variant,depth", [("standard", 42.0), ("medium", 37.0), ("low", 32.0)])
def test_golden_floyd_rose_pocket_depths(variant, depth):
    r = client.post("/api/cam/bridge/floyd-rose", json={"body_depth_variant": variant})
    assert r.status_code == 200
    assert r.json()["preset"]["routing"]["pocket_depth_mm"] == depth


@pytest.mark.parametrize("key", sorted(GOLDEN["neck"]))
def test_golden_neck_gcode_known_presets_and_styles(key):
    preset, style = key.split("|")
    r = client.post("/api/neck/gcode/generate", json={"preset": preset, "headstock_style": style, "profile": "c"})
    assert r.status_code == 200
    assert r.json()["headstock_style"] == style
    assert _sha(r.json()["gcode"]) == GOLDEN["neck"][key]


@pytest.mark.parametrize("style", sorted(GOLDEN["acoustic_perimeter"]))
def test_golden_acoustic_gcode_for_styles_with_own_outline(style):
    for op, key in (("body", "acoustic_perimeter"), ("soundhole", "acoustic_soundhole"),
                    ("binding", "acoustic_binding")):
        r = client.post(f"/api/cam/guitar/acoustic/{style}/{op}/gcode", json={}, params={"download": "false"})
        assert r.status_code == 200, (op, r.text[:200])
        assert _sha(r.json()["gcode"]) == GOLDEN[key][style], op


# ---------------------------------------------------------------- acoustic substitution (CIC-13 / CIC-14)
@pytest.mark.parametrize("style", ["oo", "parlor"])
def test_acoustic_style_without_own_outline_is_refused(style):
    """No other style's scaled outline is served (OUTLINE_FALLBACKS removed)."""
    r = client.post("/api/cam/guitar/acoustic/preview", json={"style": style})
    assert r.status_code == 422
    assert f"No outline for acoustic style: '{style}'" in r.text
    r = client.post(f"/api/cam/guitar/acoustic/{style}/body/gcode", json={}, params={"download": "false"})
    assert r.status_code == 422


@pytest.mark.parametrize("style", ["dreadnought", "jumbo", "classical", "j45", "gibson_l_00"])
def test_acoustic_reference_depths_are_never_borrowed(style):
    """CIC-14: styles whose reference was another model's get no reference depths at all."""
    r = client.post("/api/cam/guitar/acoustic/preview", json={"style": style, "include_svg": False})
    assert r.status_code == 200
    data = r.json()
    assert data["depth"] == {"endblock_mm": None, "neck_mm": None}
    assert not any(n.startswith("Reference:") for n in data["notes"])


# ---------------------------------------------------------------- electric-body substitution (XFER-037-04)
@pytest.mark.parametrize("style", ["gibson_explorer", "harmony_h44", "telecaster", "sg", "jazz_bass"])
def test_electric_body_key_without_outline_is_refused(style):
    """A known key with no real outline is an error, not a metadata or placeholder rectangle."""
    for detailed in (True, False):
        r = client.post("/api/instruments/guitar/electric-body/generate", json={"style": style, "detailed": detailed})
        assert r.status_code == 422, r.text[:200]
    r = client.get(f"/api/instruments/guitar/electric-body/styles/{style}")
    assert r.status_code == 422


@pytest.mark.parametrize("style", ["explorer", "gibson_sg"])
def test_electric_body_dims_are_measured_not_the_generic_default(style):
    """Keys with an outline but no metadata reported the generic 350 x 470 default; now their own outline's extent.

    Pins the removal of the substitution only; whether the outline's extent is correct is R3, not asserted here.
    """
    r = client.post("/api/instruments/guitar/electric-body/generate", json={"style": style, "detailed": True})
    assert r.status_code == 200
    data = r.json()
    xs = [p[0] for p in data["points"]]
    ys = [p[1] for p in data["points"]]
    assert (data["width_mm"], data["length_mm"]) != (350.0, 470.0)
    assert data["width_mm"] == pytest.approx(max(xs) - min(xs), abs=0.01)
    assert data["length_mm"] == pytest.approx(max(ys) - min(ys), abs=0.01)


def test_electric_body_unknown_style_is_404():
    r = client.get(f"/api/instruments/guitar/electric-body/styles/{UNKNOWN}")
    assert r.status_code == 404
    assert r.json()["detail"] == f"Body style '{UNKNOWN}' not found"


def test_electric_body_listing_flags_styles_without_outline():
    r = client.get("/api/instruments/guitar/electric-body/styles")
    assert r.status_code == 200
    flags = {s["id"]: s["has_detailed_outline"] for s in r.json()["styles"]}
    assert flags["stratocaster"] is True
    for style in ("gibson_explorer", "harmony_h44", "telecaster", "sg"):
        assert flags[style] is False


# ---------------------------------------------------------------- crash rows: known values
@pytest.mark.parametrize("variant", ["original_1958", "reissue_2023"])
def test_flying_v_known_variants_still_resolve(variant):
    r = client.get("/api/cam/guitar/flying_v/spec", params={"variant": variant})
    assert r.status_code == 200
    assert r.json()["variant"] == variant


def test_electric_bridge_known_id_still_resolves():
    r = client.get("/api/cam/bridge/electric/tom_abr1")
    assert r.status_code == 200
    assert r.json()["id"] == "tom_abr1"
