"""POCKET-GCODE-CONTAINMENT-001: pocket-clearing G-code is refused before generation.

Three parts:

1. Route refusal. Each of the eight routes (six pocket routes, plus the two
   polygon-offset routes POCKET-R5a added) answers 409 with the readiness detail,
   carries no program, and never reaches its planner.
2. Non-vacuity. With the readiness record swapped for a permitting one, the same
   request reaches the planner, so the gate is what stops it.
3. Repair acceptance (strict xfail). The defects behind the block, written as the
   behaviour the repair must produce: depth, passes, feeds and percent of the
   pocket cleared. They fail today. When the repair lands they pass, the strict
   marker turns that into a failure, and the marker must be removed in the same
   change. They exercise the planner directly, which the gate does not cover.
"""
from __future__ import annotations

import io
import math
import re

import pytest
from fastapi.testclient import TestClient

import app.cam.generator_readiness as readiness
from app.cam.generator_readiness import (
    GENERATOR_READINESS,
    GeneratorReadiness,
    GeneratorReadinessRecord,
)
from app.cam.generator_readiness_pocket import POCKET_ROUTE_KEYS
from app.main import app

RECT = [(0.0, 0.0), (100.0, 0.0), (100.0, 60.0), (0.0, 60.0)]
TOOL = 6.0
CONTAINED = (
    "POCKET-GCODE-CONTAINMENT-001: the pocket planner has this defect; "
    "remove this marker in the repair that fixes it"
)


def _square_points():
    return [{"x": x, "y": y} for x, y in RECT]


def _adaptive_body():
    return {"loops": [{"pts": RECT}], "tool_d": TOOL, "stepover": 0.4,
            "stepdown": 2.0, "z_rough": -6.0, "feed_xy": 1200.0, "feed_z": 300.0, "safe_z": 5.0,
            "spindle_rpm": 12000.0}  # POCKET-R9b (D26): required, else 422 before the gate


#: route key -> (path, request kwargs, [(module, attribute) the handler reaches first])
ROUTES = {
    "rmos_mvp_dxf_to_grbl": (
        "/api/rmos/wrap/mvp/dxf-to-grbl",
        lambda: {"files": {"file": ("p.dxf", io.BytesIO(b"0\nEOF\n"), "application/dxf")},
                 "data": {"spindle_rpm": "12000"}},  # POCKET-R9b (D26): required
        [("app.rmos.mvp_router", "put_bytes_attachment"),
         ("app.routers.adaptive.plan_router", "plan")],
    ),
    "adaptive_pocket_gcode": (
        "/api/cam/pocket/adaptive/gcode",
        lambda: {"json": _adaptive_body()},
        [("app.routers.adaptive.gcode_router", "plan"),
         ("app.routers.adaptive.gcode_router", "_enforce_safety_policy")],
    ),
    "adaptive_pocket_batch_export": (
        "/api/cam/pocket/adaptive/batch_export",
        lambda: {"json": _adaptive_body()},
        [("app.routers.adaptive.batch_router", "plan")],
    ),
    "vision_photo_to_gcode": (
        "/api/vision/photo-to-gcode",
        # POCKET-R8d: final depth and plunge feed are required; without them the
        # request is 422 before the gate, and the 409 check would not test the gate
        lambda: {"files": {"file": ("p.png", io.BytesIO(b"\x89PNG\r\n"), "image/png")},
                 "data": {"final_depth_mm": "6", "plunge_feed_mm_min": "300", "spindle_rpm": "12000"}},
        [("app.vision.segmentation_router", "put_bytes_attachment"),
         ("app.routers.adaptive.plan_router", "plan")],
    ),
    "pocketing_intent_gcode": (
        "/api/cam/pocketing/intent-gcode",
        lambda: {"json": {"mode": "router_3axis", "units": "mm", "context": {}, "options": {},
                          "design": {"boundary": _square_points(), "islands": [],
                                     "pocket_depth_mm": 6.0, "tool_diameter_mm": 6.0,
                                     "stepover_percent": 50.0}}},
        [("app.cam.routers.pocketing.intent_router", "plan_adaptive_l1"),
         ("app.cam.routers.pocketing.intent_router", "pocket_params_from_intent")],
    ),
    "inlay_pocket_gcode": (
        "/api/art-studio/inlay/export-gcode",
        lambda: {"json": {}},
        [("app.art_studio.inlay_router", "generate_inlay_gcode")],
    ),
    "polygon_offset_nc": (
        "/api/cam/polygon_offset.nc",
        lambda: {"json": {"polygon": RECT, "tool_dia": TOOL, "stepover": 0.4}},
        [("app.routers.polygon_offset_router", "generate_polygon_offset_nc_program")],
    ),
    "polygon_offset_n17_nc": (
        "/api/cam/polygon_offset_n17.nc",
        lambda: {"json": {"polygon": RECT, "tool_dia": TOOL}},
        [("app.cam.routers.utility.polygon_router", "toolpath_offsets")],
    ),
}

GCODE_WORD = re.compile(r"(?m)^\s*(?:N\d+\s+)?[GM]\d+")


@pytest.fixture
def client():
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture
def spies(monkeypatch):
    """Replace everything a handler reaches before emitting; record any call."""
    import importlib

    calls: list[str] = []

    def install(targets):
        for module_name, attr in targets:
            module = importlib.import_module(module_name)
            if not hasattr(module, attr):
                continue

            def spy(*args, _name=f"{module_name}.{attr}", **kwargs):
                calls.append(_name)
                raise RuntimeError(f"spy reached: {_name}")

            monkeypatch.setattr(module, attr, spy)
        return calls

    return install


# ----------------------------------------------------------------- registry

def test_every_pocket_route_has_a_blocked_record():
    assert POCKET_ROUTE_KEYS == set(ROUTES)
    for key in POCKET_ROUTE_KEYS:
        record = GENERATOR_READINESS[key]
        assert record.readiness is GeneratorReadiness.BLOCKED, key
        assert not record.permits_emission, key
        assert record.exit_condition and len(record.evidence) >= 2, key


# ----------------------------------------------------------------- refusal

@pytest.mark.parametrize("key", sorted(ROUTES))
def test_route_refuses_with_409_and_no_program(client, spies, key):
    path, kwargs, targets = ROUTES[key]
    calls = spies(targets)
    response = client.post(path, **kwargs())
    assert response.status_code == 409, response.text
    detail = response.json()["detail"]
    assert detail["reason"] == "POCKET_GCODE_NOT_MANUFACTURING_QUALIFIED"
    assert detail["order_id"] == "POCKET-GCODE-CONTAINMENT-001"
    assert detail["readiness"]["code"] == "GENERATOR_READINESS_BLOCKED"
    assert detail["readiness"]["route"] == key
    assert not GCODE_WORD.search(response.text.replace("\\n", "\n"))
    assert "X-GCode-SHA256" not in response.headers
    assert calls == [], f"{key} reached {calls} before refusing"


# ----------------------------------------------------------------- non-vacuity

# A spy that raises yields a bare 500 without the request-id header.
@pytest.mark.allow_missing_request_id
@pytest.mark.parametrize("key", sorted(ROUTES))
def test_gate_is_what_stops_the_route(client, spies, monkeypatch, key):
    """With a permitting record the same request gets past the gate."""
    path, kwargs, targets = ROUTES[key]
    calls = spies(targets)
    permitting = dict(readiness.GENERATOR_READINESS)
    permitting[key] = GeneratorReadinessRecord(
        route=key,
        readiness=GeneratorReadiness.GOVERNED_BY_ASSET_AUTHORITY,
        reason="test only",
        exit_condition="test only",
    )
    monkeypatch.setattr(readiness, "GENERATOR_READINESS", permitting)
    response = client.post(path, **kwargs())
    body = response.text
    assert "POCKET_GCODE_NOT_MANUFACTURING_QUALIFIED" not in body, key
    assert calls or response.status_code != 409, (
        f"{key}: still refused with the gate open -- the gate is not what stops it"
    )


# ----------------------------------------------------------------- repair acceptance

def _percent_cleared(moves, tool_d=TOOL):
    """Delegates to the shared cut measurement (POCKET-R1, tests/_pocket_cut_metrics.py)."""
    from _pocket_cut_metrics import measure_cut

    return measure_cut(moves, RECT, (), tool_d).percent_cleared


def _plan(**overrides):
    from app.routers.adaptive.plan_router import plan
    from app.schemas.adaptive_schemas import PlanIn

    body = _adaptive_body()
    body.update(overrides)
    return plan(PlanIn(**body))["moves"]


def test_witness_coverage_metric_is_not_vacuous():
    """The metric reads ~99% for the raw offset rings, so a low plan() score is real."""
    from app.cam.adaptive_core_l1 import build_offset_stacks_robust

    rings = build_offset_stacks_robust(RECT, [], TOOL, 0.4, 0.0)
    moves = [{"z": -1.0}] + [{"x": x, "y": y} for ring in rings for x, y in ring + ring[:1]]
    assert _percent_cleared(moves) > 95.0


def test_plan_clears_at_least_95_percent_of_the_pocket():
    """P-01 fixed by POCKET-R1 (adaptive_respace keeps every vertex); marker removed."""
    assert _percent_cleared(_plan()) >= 95.0


def test_plan_cuts_in_stepdown_passes_to_the_requested_depth():
    """P-02 fixed by POCKET-R6a (depth_passes in every caller); marker removed.

    Depths in the order first cut. The #514 version used ascending sorted(),
    giving [-6, -4, -2], so it could never pass; the strict xfail hid that.
    """
    depths = list(dict.fromkeys(round(m["z"], 3) for m in _plan() if m.get("z") is not None and m["z"] < 0))
    assert depths == [-2.0, -4.0, -6.0], depths
    assert len(depths) == math.ceil(6.0 / 2.0)


def test_plunges_use_the_plunge_feed_and_cuts_use_the_xy_feed():
    """P-03 fixed by POCKET-R6b (to_toolpath feed_z, PlanIn.feed_z); marker removed."""
    moves = _plan(feed_xy=1200.0, feed_z=100.0)
    plunges = [m for m in moves if m.get("z") is not None and m["z"] < 0 and "x" not in m]
    cuts = [m for m in moves if "x" in m and m.get("code") == "G1"]
    assert plunges and all(m.get("f") == 100.0 for m in plunges), plunges
    assert cuts and max(m["f"] for m in cuts) <= 1200.0


def test_plan_request_rejects_unknown_parameter_names():
    """P-04 fixed by POCKET-R7a (PlanIn extra="forbid"); marker removed."""
    from pydantic import ValidationError

    from app.schemas.adaptive_schemas import PlanIn

    try:
        PlanIn(loops=[{"pts": RECT}], tool_d=TOOL, z_final=-6.0, feed=500.0, plunge=100.0)
        rejected = False
    except ValidationError:
        rejected = True
    assert rejected, "z_final/feed/plunge were accepted and silently dropped"
