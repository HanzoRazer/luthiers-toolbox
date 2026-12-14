"""J2: acoustic perimeter and binding take a cut direction. There is no default.

Spindle is M3, clockwise. Climb outside travels CW; climb inside travels CCW.
Conventional reverses that. Before this, the offset library's contour was
counter-clockwise for both an outside and an inside dreadnought offset
(signed area about 200968 and 190122).
"""

from __future__ import annotations

import importlib

import pytest

from app.generators.acoustic_body_generator import AcousticBodyGenerator
from app.generators.acoustic_cut_direction import orient_cut_travel, signed_area
from app.instrument_geometry.datum import DatumContractError

BODY = "/api/cam/guitar/acoustic/dreadnought/body/gcode"
BINDING = "/api/cam/guitar/acoustic/dreadnought/binding/gcode"


def _area(points) -> float:
    count = len(points)
    return sum(
        points[index][0] * points[(index + 1) % count][1]
        - points[(index + 1) % count][0] * points[index][1]
        for index in range(count)
    ) / 2.0


def _outline():
    return AcousticBodyGenerator.from_style("dreadnought").generate_outline().points


@pytest.mark.parametrize(
    ("cut_direction", "inside", "ccw"),
    [
        ("climb", False, False),
        ("climb", True, True),
        ("conventional", False, True),
        ("conventional", True, False),
    ],
)
def test_four_windings_of_one_outline(cut_direction, inside, ccw):
    generator = AcousticBodyGenerator.from_style("dreadnought")
    offset = -3.175 if inside else 3.175
    travelled = orient_cut_travel(
        generator._offset_path(_outline(), offset),
        cut_direction,
        inside=inside,
    )
    area = _area(travelled)
    assert abs(area) > 1.0
    assert (area > 0) is ccw
    assert (signed_area(travelled) > 0) is ccw


def test_climb_and_conventional_are_opposites_of_the_same_contour():
    generator = AcousticBodyGenerator.from_style("dreadnought")
    offset = generator._offset_path(_outline(), 3.175)
    climb = _area(orient_cut_travel(offset, "climb", inside=False))
    conventional = _area(orient_cut_travel(offset, "conventional", inside=False))
    assert climb == pytest.approx(-conventional)
    assert climb < 0


def test_omitted_manual_and_mixed_are_refused():
    generator = AcousticBodyGenerator.from_style("dreadnought")
    with pytest.raises(DatumContractError, match="cut direction is required"):
        generator.generate_perimeter_gcode()
    for name in ("manual", "mixed"):
        with pytest.raises(DatumContractError, match="manual and mixed are not defined"):
            generator.generate_perimeter_gcode(cut_direction=name)
        with pytest.raises(DatumContractError, match="manual and mixed are not defined"):
            generator.generate_binding_channel_gcode(cut_direction=name)


def test_program_header_states_the_travel():
    generator = AcousticBodyGenerator.from_style("dreadnought", spindle_rpm=12000)
    outside = generator.generate_perimeter_gcode(cut_direction="climb")
    inside = generator.generate_perimeter_gcode(cut_direction="climb", offset_direction="inside")
    conventional = generator.generate_perimeter_gcode(cut_direction="conventional")
    binding = generator.generate_binding_channel_gcode(cut_direction="climb")
    assert "( Cut direction: climb, outside, travel CW, spindle M3 CW )" in outside
    assert "( Cut direction: climb, inside, travel CCW, spindle M3 CW )" in inside
    assert "( Cut direction: conventional, outside, travel CCW, spindle M3 CW )" in conventional
    assert "( Cut direction: climb, inside, travel CCW, spindle M3 CW )" in binding


@pytest.fixture
def readiness_lifted(monkeypatch):
    module = importlib.import_module("app.routers.cam.guitar.acoustic_cam_router")
    monkeypatch.setattr(module, "_readiness_gate", lambda route_key: None)


@pytest.mark.parametrize("route", [BODY, BINDING])
def test_missing_cut_direction_is_422(client, readiness_lifted, route):
    response = client.post(route, params={"download": "false"}, json={})
    assert response.status_code == 422, response.text
    assert "gcode" not in response.json()


@pytest.mark.parametrize("route", [BODY, BINDING])
@pytest.mark.parametrize("cut_direction", ["manual", "mixed"])
def test_manual_and_mixed_are_422(client, readiness_lifted, route, cut_direction):
    response = client.post(
        route,
        params={"download": "false"},
        json={"cut_direction": cut_direction, "machine": {"spindle_rpm": 12000}},
    )
    assert response.status_code == 422, response.text
    assert "manual and mixed are not defined" in response.text
    assert "gcode" not in response.json()
