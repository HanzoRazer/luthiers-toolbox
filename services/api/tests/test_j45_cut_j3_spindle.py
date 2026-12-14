"""WO-J45-CUT-J3: an acoustic program takes the requested spindle speed.

The pocket path's D26 word and D27 limit check are the refusal. A missing,
non-positive, non-integer, or over-limit speed is refused. Outline preview
and the J-45 starting-geometry read-back write no program, so they take no speed.
"""
from __future__ import annotations

import importlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.cam.generator_readiness import GENERATOR_READINESS, GeneratorReadiness
from app.generators.acoustic_body_generator import AcousticBodyGenerator
from app.instrument_geometry.body.j45_v5 import resolve_brunel_v5
from app.instrument_geometry.datum import DatumContractError
from app.routers.cam.guitar.acoustic_cam_router import OutlinePreviewRequest

REPO = Path(__file__).resolve().parents[3]
ACOUSTIC_PATH = (
    "services/api/app/generators/acoustic_body_generator.py",
    "services/api/app/generators/acoustic_j45_adapter.py",
    "services/api/app/generators/body_generator.py",
    "services/api/app/routers/cam/guitar/acoustic_cam_router.py",
)
ROUTES = (
    "/api/cam/guitar/acoustic/dreadnought/body/gcode",
    "/api/cam/guitar/acoustic/dreadnought/soundhole/gcode",
    "/api/cam/guitar/acoustic/dreadnought/binding/gcode",
)
PROGRAMS = (
    ("generate_perimeter_gcode", {"cut_direction": "climb"}),
    ("generate_soundhole_gcode", {}),
    ("generate_binding_channel_gcode", {"cut_direction": "climb"}),
)
PROFILE = "GRBL_3018_Default"


def _spindle_lines(program: str) -> list[str]:
    return [line.split(" (", 1)[0] for line in program.splitlines() if line.startswith("M3 ")]


def _program(style: str, rpm: int, method: str, kwargs: dict, **factory):
    generator = AcousticBodyGenerator.from_style(style, spindle_rpm=rpm, **factory)
    return getattr(generator, method)(**kwargs)


@pytest.fixture
def readiness_lifted(monkeypatch):
    module = importlib.import_module("app.routers.cam.guitar.acoustic_cam_router")
    monkeypatch.setattr(module, "_readiness_gate", lambda route_key: None)


def test_usage_example_shows_spindle_and_cut_direction():
    doc = AcousticBodyGenerator.__doc__ or ""
    assert "spindle_rpm=12000" in doc
    assert 'cut_direction="climb"' in doc
    assert "tool_diameter_mm=6.35" in doc
    assert "18000" not in doc


def test_no_18000_literal_on_the_acoustic_path():
    for rel in ACOUSTIC_PATH:
        text = (REPO / rel).read_text(encoding="utf-8")
        assert "18000" not in text, rel


def test_preview_request_and_client_send_no_spindle():
    assert "spindle_rpm" not in OutlinePreviewRequest.model_fields
    client = (REPO / "packages/client/src/api/projects.ts").read_text(encoding="utf-8")
    start = client.index("export async function previewProjectBody")
    end = client.index("export async function", start + 1)
    body = client[start:end]
    assert "spindle" not in body
    assert "18000" not in body


def test_preview_route_needs_no_spindle(client):
    response = client.post(
        "/api/cam/guitar/acoustic/preview",
        json={"style": "dreadnought", "scale": 1.0},
    )
    assert response.status_code == 200, response.text
    assert "M3" not in response.text


def test_j45_adapter_outline_needs_no_spindle():
    source = (REPO / "services/api/app/generators/acoustic_j45_adapter.py").read_text(encoding="utf-8")
    assert 'from_style("j45", resolved_j45=resolved).generate_outline()' in source
    outline = AcousticBodyGenerator.from_style("j45", resolved_j45=resolve_brunel_v5()).generate_outline()
    assert outline.points
    assert "M3" not in outline.to_svg()


def test_body_generator_acoustic_callers_set_no_spindle():
    from app.generators.body_generator import BodyGenerator

    project = SimpleNamespace(spec=SimpleNamespace(model_id="dreadnought"))
    wrapped = BodyGenerator.from_project(project, machine="txrx_router")
    assert wrapped.delegate.spindle_rpm is None
    assert wrapped.delegate.machine_profile_id is None
    assert wrapped.delegate.generate_outline().points
    direct = BodyGenerator.for_model("jumbo", machine="txrx_router")
    assert direct.delegate.spindle_rpm is None
    assert direct.delegate.machine_profile_id is None


def test_from_project_carries_scale_soundhole_and_spindle():
    """from_project reads the project. for_model has no project and stays from_style."""
    from app.generators.body_generator import BodyGenerator

    project = SimpleNamespace(
        spec=SimpleNamespace(model_id="dreadnought"),
        scale=0.5,
        soundhole_diameter_mm=90.0,
        machine={"spindle_rpm": 14000},
    )
    wrapped = BodyGenerator.from_project(project, machine="txrx_router")
    delegate = wrapped.delegate
    assert delegate.scale == 0.5
    assert delegate.soundhole_diameter_mm == 90.0
    assert delegate.spindle_rpm == 14000
    program = delegate.generate_perimeter_gcode(cut_direction="climb")
    assert _spindle_lines(program) == ["M3 S14000"]

    bare = SimpleNamespace(spec=SimpleNamespace(model_id="dreadnought"))
    refused = BodyGenerator.from_project(bare, machine="txrx_router")
    assert refused.delegate.spindle_rpm is None
    with pytest.raises(ValueError, match="must be > 0"):
        refused.delegate.generate_perimeter_gcode(cut_direction="climb")


@pytest.mark.parametrize(("method", "kwargs"), PROGRAMS)
@pytest.mark.parametrize(
    ("rpm", "message"),
    [
        (None, "must be > 0"),
        (0, "must be > 0"),
        (-1, "must be > 0"),
        (-1.5, "must be > 0"),
        ("12000", "must be > 0"),
        (True, "must be an integer"),
        (12000.4, "must be an integer"),
        (12000.0, "must be an integer"),
    ],
)
def test_generator_refuses_an_illegal_speed(method, kwargs, rpm, message):
    generator = AcousticBodyGenerator.from_style("dreadnought", spindle_rpm=rpm)
    with pytest.raises(ValueError, match=message):
        getattr(generator, method)(**kwargs)


@pytest.mark.parametrize(("method", "kwargs"), PROGRAMS)
@pytest.mark.parametrize("rpm", [float("nan"), float("inf"), float("-inf")])
def test_generator_refuses_a_non_finite_speed(method, kwargs, rpm):
    generator = AcousticBodyGenerator.from_style("dreadnought", spindle_rpm=rpm)
    with pytest.raises(ValueError, match="finite"):
        getattr(generator, method)(**kwargs)


def test_generator_refuses_a_speed_above_the_machine_limit():
    generator = AcousticBodyGenerator.from_style(
        "dreadnought", spindle_rpm=12001, machine_profile_id=PROFILE,
    )
    for method, kwargs in PROGRAMS:
        with pytest.raises(ValueError, match=r"spindle.max_rpm 12000"):
            getattr(generator, method)(**kwargs)


def test_generator_refuses_an_unknown_profile():
    generator = AcousticBodyGenerator.from_style(
        "dreadnought", spindle_rpm=12000, machine_profile_id="not-a-machine",
    )
    with pytest.raises(ValueError, match="unknown machine_profile_id"):
        generator.generate_perimeter_gcode(cut_direction="climb")


@pytest.mark.parametrize("rpm", [8000, 12000, 16000])
@pytest.mark.parametrize(("method", "kwargs"), PROGRAMS)
def test_dreadnought_m3_equals_the_request(rpm, method, kwargs):
    program = _program("dreadnought", rpm, method, kwargs)
    assert _spindle_lines(program) == [f"M3 S{rpm}"]


def test_a_profile_that_allows_the_speed_is_written():
    program = _program(
        "dreadnought", 12000, "generate_perimeter_gcode",
        {"cut_direction": "climb"}, machine_profile_id=PROFILE,
    )
    assert _spindle_lines(program) == ["M3 S12000"]


@pytest.mark.parametrize(("method", "kwargs"), PROGRAMS)
def test_j45_m3_equals_the_request_when_emission_is_allowed(monkeypatch, method, kwargs):
    adapter = importlib.import_module("app.generators.acoustic_j45_adapter")
    monkeypatch.setattr(adapter, "require_emittable_outline", lambda *args, **kwargs: None)
    program = _program(
        "j45", 9000, method, kwargs, resolved_j45=resolve_brunel_v5(),
    )
    assert _spindle_lines(program) == ["M3 S9000"]


def test_a_legal_speed_does_not_make_j45_emittable():
    generator = AcousticBodyGenerator.from_style(
        "j45", resolved_j45=resolve_brunel_v5(), spindle_rpm=9000,
    )
    with pytest.raises(DatumContractError) as caught:
        generator.generate_perimeter_gcode(cut_direction="climb")
    assert caught.value.code == "provisional_evidence"


@pytest.mark.parametrize("route", ROUTES)
def test_route_refuses_a_missing_spindle(client, route):
    omitted = client.post(
        route, params={"download": "false"}, json={"cut_direction": "climb", "machine": {}},
    )
    absent = client.post(route, params={"download": "false"}, json={"cut_direction": "climb"})
    for response in (omitted, absent):
        assert response.status_code == 422, response.text
        assert "Field required" in response.text
        assert "M3" not in response.text


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize(
    ("rpm", "fragment"),
    [
        (0, "greater than 0"),
        (-5, "greater than 0"),
        (12000.4, "valid integer"),
        (12000.0, "valid integer"),
        ("12000", "valid integer"),
        (True, "must be an integer"),
    ],
)
def test_route_refuses_zero_negative_and_non_integer(client, route, rpm, fragment):
    response = client.post(
        route,
        params={"download": "false"},
        json={"cut_direction": "climb", "machine": {"spindle_rpm": rpm}},
    )
    assert response.status_code == 422, response.text
    assert fragment in response.text
    assert "M3" not in response.text


@pytest.mark.parametrize("route", ROUTES)
def test_route_refuses_a_speed_above_the_machine_limit(client, readiness_lifted, route):
    response = client.post(
        route,
        params={"download": "false"},
        json={
            "cut_direction": "climb",
            "machine": {"spindle_rpm": 12001, "machine_profile_id": PROFILE},
        },
    )
    assert response.status_code == 422, response.text
    detail = response.json()["detail"]
    assert detail["reason"] == "PLANNER_INPUT_OUT_OF_RANGE"
    assert "spindle.max_rpm 12000" in detail["message"]
    assert "M3" not in response.text


@pytest.mark.parametrize("route", ROUTES)
def test_an_integer_spindle_still_emits(client, readiness_lifted, route):
    response = client.post(
        route,
        params={"download": "false"},
        json={"cut_direction": "climb", "machine": {"spindle_rpm": 12000}},
    )
    assert response.status_code == 200, response.text
    assert _spindle_lines(response.json()["gcode"]) == ["M3 S12000"]


@pytest.mark.parametrize("route", ROUTES)
def test_route_writes_the_requested_speed_when_the_gate_is_lifted(client, readiness_lifted, route):
    response = client.post(
        route,
        params={"download": "false"},
        json={"cut_direction": "climb", "machine": {"spindle_rpm": 15000}},
    )
    assert response.status_code == 200, response.text
    assert _spindle_lines(response.json()["gcode"]) == ["M3 S15000"]


def test_the_readiness_gate_still_blocks_a_legal_spindle(client):
    response = client.post(
        ROUTES[0],
        params={"download": "false"},
        json={"cut_direction": "climb", "machine": {"spindle_rpm": 12000}},
    )
    assert response.status_code == 422, response.text
    assert response.json()["detail"]["code"] == "GENERATOR_READINESS_BLOCKED"
    assert "M3" not in response.text
    assert GENERATOR_READINESS["acoustic_body"].readiness is GeneratorReadiness.BLOCKED


def test_ledger_closes_the_spindle_rows_and_leaves_j4_open():
    items = {
        item["id"]: item
        for item in json.loads((REPO / "services/api/tests/pocket_open_items.json").read_text(encoding="utf-8"))["items"]
    }
    assert items[123]["status"] == "CLOSED"
    assert items[123]["closed"]["test"].endswith("test_j45_cut_j3_spindle.py")
    assert items[130]["status"] == "CLOSED"
    assert "cut_direction" in items[130]["item"]
    assert items[131]["closed"] is None
    assert items[131]["closes_in"] == "J4"
    assert "J4" in items[131]["item"]
    for open_id in (122, 124, 126, 131):
        assert items[open_id]["closed"] is None
        assert items[open_id]["status"] != "CLOSED"
