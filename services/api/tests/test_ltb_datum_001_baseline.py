"""Inventory of the J-45 and Benedetto consumers on the LTB-DATUM-001 baseline.

The reported datum commit is not in this tree. These checks lock the consumers
that are actually present. They are not the synthetic passes described for
that missing commit.
"""

from __future__ import annotations

import json
from pathlib import Path

from app.calculators.soundhole_presets import get_preset
from app.cam.generator_readiness import GeneratorReadiness, resolve_generator_readiness
from app.instrument_geometry.body.j45_bulge import (
    J45_BODY_OUTLINE,
    J45_BODY_OUTLINE_WITH_BULGE,
)
from app.instrument_geometry.body.outlines import get_body_outline

APP = Path(__file__).resolve().parents[1] / "app"
SPEC = APP / "instrument_geometry" / "specs" / "gibson_j45.json"


def test_j45_export_outline_drops_the_stored_bulge() -> None:
    exported = get_body_outline("j45", detailed=True)
    assert exported == J45_BODY_OUTLINE
    assert all(len(point) == 2 for point in exported)
    assert all(len(point) == 5 for point in J45_BODY_OUTLINE_WITH_BULGE)
    generator = (APP / "generators" / "acoustic_body_generator.py").read_text(encoding="utf-8")
    assert "get_body_outline(style_str, scale=self.scale, detailed=True)" in generator


def test_j45_soundhole_sources_disagree_and_have_no_drawing_center() -> None:
    spec = json.loads(SPEC.read_text(encoding="utf-8"))
    assert spec["dimensions"]["soundhole_diameter_mm"] == 101.6
    assert "soundhole_center_mm" not in spec["dimensions"]
    preset = get_preset("gibson_j45")
    assert preset is not None
    diameter = preset["ports"][0].diameter_equiv_mm
    assert abs(diameter - 98.0) < 0.01
    assert spec["dimensions"]["lower_bout_mm"] == 412.0
    assert preset["body_length_mm"] == 502


def test_benedetto_headstock_builder_has_no_caller() -> None:
    hits = sorted(
        path.relative_to(APP).as_posix()
        for path in APP.rglob("*.py")
        if "HeadstockStyle.BENEDETTO" in path.read_text(encoding="utf-8")
    )
    assert hits == ["generators/neck_headstock_geometry.py"]
    models = (APP / "routers" / "neck" / "guitar_models_router.py").read_text(encoding="utf-8")
    assert "HeadstockStyle.BENEDETTO" not in models


def test_headstock_transition_gcode_stays_blocked() -> None:
    record = resolve_generator_readiness("headstock_transition_gcode")
    assert record.readiness is GeneratorReadiness.BLOCKED
