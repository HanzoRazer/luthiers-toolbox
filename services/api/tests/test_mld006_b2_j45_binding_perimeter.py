"""MLD-006 B2: new J-45 binding readers use the closed Brunel v5 perimeter.

Historical observations on the legacy 30-point inset, not expected v5 outputs:
design closed the JSON ring at 1510.86 mm; style-mode strip-length omitted the
closing edge and reported 1485.52 mm.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.calculators.binding_math import distance_2d, polyline_length
from app.instrument_geometry.body.j45_bulge import J45_BODY_OUTLINE
from app.instrument_geometry.body.j45_datum import sample_perimeter
from app.instrument_geometry.body.j45_output import EMITTABLE_J45_EVIDENCE, PREVIEW_CHORD_ERROR_MM
from app.instrument_geometry.body.j45_v5 import mold_cavity_reference, resolve_brunel_v5
from app.instrument_geometry.datum import DatumContractError
from app.main import app
from app.routers.binding_design_router import resolve_body_outline

client = TestClient(app)

BODY_OUTLINES_PATH = (
    Path(__file__).resolve().parents[1]
    / "app"
    / "instrument_geometry"
    / "body"
    / "body_outlines.json"
)
LEGACY_INSET_FIRST = (199.23, 504.82)
DREADNOUGHT_DESIGN_PERIMETER_MM = 1708.78
DREADNOUGHT_STRIP_PERIMETER_MM = 1602.267661145449
EXPLICIT_PERIMETER_MM = 1234.5


def _sampled_v5() -> list[tuple[float, float]]:
    return [
        (float(x), float(y))
        for x, y in sample_perimeter(resolve_brunel_v5().perimeter, PREVIEW_CHORD_ERROR_MM)
    ]


def _closed_v5() -> list[tuple[float, float]]:
    points = _sampled_v5()
    if points[0] != points[-1]:
        points = points + [points[0]]
    return points


def _j45_binding_lengths(alias: str) -> tuple[dict, dict]:
    design = client.post("/api/binding/design", json={"body_style": alias})
    strip = client.post(
        "/api/binding/strip-length",
        json={"body_style": alias, "installation_method": "single_continuous"},
    )
    assert design.status_code == 200, design.text
    assert strip.status_code == 200, strip.text
    return design.json(), strip.json()


@pytest.mark.parametrize("alias", ["j45", "j-45"])
def test_supported_aliases_select_closed_brunel_v5(alias: str) -> None:
    sampled = _sampled_v5()
    closed = _closed_v5()
    canonical, served = resolve_body_outline(alias)
    assert canonical == "j45"
    assert served[0] == (0.0, 0.0)
    assert served[0] != LEGACY_INSET_FIRST
    assert len(served) != 30
    assert served == closed
    assert served[0] == served[-1]
    assert served.count(served[0]) == 2
    assert len(served) == len(sampled) + 1


@pytest.mark.parametrize("alias", ["j45", "j-45"])
def test_design_and_strip_agree_with_closed_v5_perimeter(alias: str) -> None:
    closed = _closed_v5()
    expected = polyline_length(closed)
    design_body, strip_body = _j45_binding_lengths(alias)
    assert design_body["body_style_resolved"] == "j45"
    assert design_body["body_outline_point_count"] == len(closed)
    assert design_body["body_perimeter_mm"] == round(expected, 2)
    assert round(strip_body["perimeter_mm"], 2) == round(expected, 2)
    assert design_body["body_perimeter_mm"] == round(strip_body["perimeter_mm"], 2)
    assert design_body["body_perimeter_mm"] != 1510.86
    assert round(strip_body["perimeter_mm"], 2) != 1485.52


@pytest.mark.parametrize("alias", ["j45", "j-45"])
def test_closing_edge_is_counted_once(alias: str) -> None:
    sampled = _sampled_v5()
    closed_length = polyline_length(_closed_v5())
    open_length = polyline_length(sampled)
    closing_edge = distance_2d(sampled[-1], sampled[0])
    design_body, strip_body = _j45_binding_lengths(alias)
    doubled = round(open_length + 2.0 * closing_edge, 2)
    assert design_body["body_perimeter_mm"] == round(closed_length, 2)
    assert round(strip_body["perimeter_mm"], 2) == round(closed_length, 2)
    assert design_body["body_perimeter_mm"] != round(open_length, 2)
    assert round(strip_body["perimeter_mm"], 2) != round(open_length, 2)
    assert design_body["body_perimeter_mm"] != doubled
    assert round(strip_body["perimeter_mm"], 2) != doubled


def test_canonical_resolver_failure_refuses_without_legacy_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom() -> None:
        raise DatumContractError("missing_spec", "Brunel v5 unavailable")

    monkeypatch.setattr(
        "app.instrument_geometry.body.j45_v5.resolve_brunel_v5",
        _boom,
    )

    for path, payload in (
        ("/api/binding/design", {"body_style": "j45"}),
        ("/api/binding/strip-length", {"body_style": "j-45"}),
    ):
        response = client.post(path, json=payload)
        assert response.status_code == 422, response.text
        detail = response.json()["detail"]
        assert detail["code"] == "DATUM_CONTRACT_REFUSED"
        assert detail["datum_code"] == "missing_spec"
        assert "1510.86" not in response.text
        assert "1485.52" not in response.text


@pytest.mark.parametrize("alias", ["j_45", "gibson-j45", "j45-copy"])
def test_unsupported_j45_aliases_remain_unsupported(alias: str) -> None:
    design = client.post("/api/binding/design", json={"body_style": alias})
    strip = client.post("/api/binding/strip-length", json={"body_style": alias})
    assert design.status_code == 404
    assert strip.status_code == 404


def test_explicit_perimeter_keeps_caller_length() -> None:
    response = client.post(
        "/api/binding/strip-length",
        json={"perimeter_mm": EXPLICIT_PERIMETER_MM},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["perimeter_mm"] == EXPLICIT_PERIMETER_MM
    assert body["recommended_length_mm"] == 7417.0
    assert body["order_length_mm"] == 7450.0


def test_dreadnought_design_strip_and_listing_are_unchanged() -> None:
    design = client.post("/api/binding/design", json={"body_style": "dreadnought"})
    strip = client.post("/api/binding/strip-length", json={"body_style": "dreadnought"})
    styles = client.get("/api/binding/styles")
    assert design.status_code == 200, design.text
    assert strip.status_code == 200, strip.text
    assert styles.status_code == 200, styles.text

    design_body = design.json()
    strip_body = strip.json()
    listing = next(item for item in styles.json()["styles"] if item["id"] == "dreadnought")

    assert design_body["body_outline_point_count"] == 12
    assert design_body["body_perimeter_mm"] == DREADNOUGHT_DESIGN_PERIMETER_MM
    assert strip_body["perimeter_mm"] == DREADNOUGHT_STRIP_PERIMETER_MM
    assert listing == {
        "id": "dreadnought",
        "point_count": 12,
        "aliases": ["dreadnought", "dread"],
    }


def test_j45_styles_entry_matches_served_geometry() -> None:
    styles = client.get("/api/binding/styles")
    assert styles.status_code == 200, styles.text
    listing = next(item for item in styles.json()["styles"] if item["id"] == "j45")
    _, served = resolve_body_outline("j45")
    assert listing["aliases"] == ["j45", "j-45"]
    assert listing["point_count"] == len(served)
    assert listing["point_count"] != 30
    assert listing["point_count"] == len(_closed_v5())


def test_j45_binding_checks_still_run_on_served_geometry() -> None:
    design = client.post(
        "/api/binding/design",
        json={"body_style": "j45", "binding_material": "abs_plastic", "binding_width_mm": 2.5},
    )
    strip = client.post(
        "/api/binding/strip-length",
        json={
            "body_style": "j45",
            "installation_method": "single_continuous",
            "binding_material": "abs_plastic",
            "strip_width_mm": 2.5,
        },
    )
    assert design.status_code == 200, design.text
    assert strip.status_code == 200, strip.text
    analysis = design.json()["binding_path_analysis"]
    assert analysis["total_length_mm"] == design.json()["body_perimeter_mm"]
    assert analysis["minimum_safe_radius_mm"] > 0
    assert "tight_curves" in analysis
    assert "miter_joints" in analysis
    assert isinstance(design.json()["corner_miters"], list)
    assert strip.json()["overlap_allowance_mm"] == 10.0
    assert strip.json()["handling_waste_mm"] > 0
    assert strip.json()["order_length_mm"] % 50 == 0
    assert strip.json()["order_length_mm"] >= strip.json()["recommended_length_mm"]


def test_legacy_outline_and_historical_sources_are_unchanged() -> None:
    outlines = json.loads(BODY_OUTLINES_PATH.read_text(encoding="utf-8"))
    assert len(outlines["j45"]) == 30
    assert tuple(outlines["j45"][0]) == LEGACY_INSET_FIRST
    assert len(J45_BODY_OUTLINE) == 30
    assert J45_BODY_OUTLINE[0][:2] == LEGACY_INSET_FIRST


def test_jd6_and_machining_gates_stay_closed() -> None:
    cavity = mold_cavity_reference(resolve_brunel_v5())
    assert cavity["clearance_mm"] == 0.0
    assert cavity["includes_inset"] is False
    assert EMITTABLE_J45_EVIDENCE == frozenset()

    preview = client.post(
        "/api/cam/guitar/acoustic/preview",
        json={"style": "j45", "scale": 1.0},
    )
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["provisional"] is True
    assert {"gcode", "toolpath"}.isdisjoint(body)
