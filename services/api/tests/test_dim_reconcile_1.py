"""WO-DIM-RECONCILE-1 acceptance.

Flat-top thicknesses, J-45 side lengths, body-size provenance, D-28 variants,
and J-45 CAM programs that must stay byte-identical.
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

import pytest

from app.generators.acoustic_body_generator import AcousticBodyGenerator
from app.generators.acoustic_j45_mould import generate_mould_half_gcode
from app.instrument_geometry.body.j45_side_length import j45_side_lengths
from app.instrument_geometry.dimension_variant import (
    DimensionVariantError,
    require_variants,
    starting_value,
)
from app.instrument_geometry.flat_top_thickness import (
    SHARED_ID,
    load_shared_plate_thickness,
    resolve_flat_top_thickness,
)
from app.instrument_geometry.guitars import dreadnought, j_45
from app.instrument_geometry.specs import martin_d28_1937 as d28

API = Path(__file__).resolve().parents[1]
SPECS = API / "app" / "instrument_geometry" / "specs"
REGISTRY = API / "app" / "instrument_geometry" / "instrument_model_registry.json"
SHARED = SPECS / "flat_top_plate_thickness.json"
ARNOLD = (
    "Arnold 1937 D-28 #65260, DXF sha256_16 d9caa0f5091587a0 body / "
    "f8aae79fbf7b0495 section A-A"
)

# Captured on main aac4718f before this change. Mould setup is the J5 test fixture.
_MOULD = {
    ("bass", "conventional"): "54cae0cf4dc3bf0fab91131923158507f6bb4f8adc465d2db1bce828b78768a9",
    ("bass", "climb"): "8619b39086b2cc6afff62137cba5c8dafce5a46d425b2ccf2bbdb57e9901b503",
    ("treble", "conventional"): "acc03279bf0bac22b6a76bbc2bbc802861710a04cd556a58a800641eed9e1f47",
    ("treble", "climb"): "edc759420e355dc0e522984ea4072137fd997d7cdb916950a55a58691f84b756",
}
_BODY = {
    ("perimeter", "climb"): "1345781247f32673217444023d48a7cd56fc3cf3d59e4bd4f59243588e7f95e7",
    ("perimeter", "conventional"): "fc794e99e3fd9b2e722d4323aaf2de7c49323cf4ee15e4677755e39aa38537de",
    ("binding", "climb"): "6fa9d4176bb1d7681f5c3f45fb0ff06c09c3f1f54bf3e247f274ad344158da73",
    ("binding", "conventional"): "ee97b677925e9c069974191395a60463aaef49e67e5c5766b4314e26f9133916",
}
_SOUNDHOLE = "47de79eefc6e177cba9021077c7eaca5dd25146124ca198b47d0faff42542286"


def _registry():
    return json.loads(REGISTRY.read_text(encoding="utf-8"))["models"]


def _spec(name: str) -> dict:
    return json.loads((SPECS / name).read_text(encoding="utf-8"))


def test_shared_thickness_entry_exists_once():
    assert list(SPECS.glob("flat_top_plate_thickness.json")) == [SHARED]
    shared = load_shared_plate_thickness()
    assert shared["id"] == SHARED_ID
    expected = {"top_mm": 2.4, "back_mm": 2.6, "sides_before_bending_mm": 2.2}
    for key, value in expected.items():
        records = require_variants(shared[key], key)
        assert len(records) == 1
        assert records[0]["provenance"] == "MEASURED"
        assert records[0]["starting"] is True
        assert "Ross Echols" in records[0]["source"]
        assert starting_value(shared[key], key) == value


def test_j45_and_d28_resolve_thickness_from_the_shared_entry():
    for model_id in ("j_45", "martin_d28_1937"):
        resolved = resolve_flat_top_thickness(model_id)
        assert resolved["top_mm"] == 2.4
        assert resolved["back_mm"] == 2.6
        assert resolved["sides_before_bending_mm"] == 2.2
        assert resolved["ref"] == SHARED_ID
    assert j_45.MODEL_INFO["plate_thickness_ref"] == SHARED_ID
    assert _registry()["j_45"]["plate_thickness_ref"] == SHARED_ID
    assert _spec("martin_d28_1937.json")["plate_thickness_ref"] == SHARED_ID
    assert d28.PLATE_THICKNESS_REF == SHARED_ID
    assert "top_mm" not in j_45.MODEL_INFO
    assert "2.4" not in json.dumps(j_45.MODEL_INFO)


def _assert_unknown_nonstarting(quantity, expected):
    records = require_variants(quantity, "thickness")
    assert records
    assert all(record["starting"] is False for record in records)
    assert all(record["provenance"] == "UNKNOWN" for record in records)
    assert any(record["value"] == expected for record in records)
    with pytest.raises(DimensionVariantError):
        starting_value(quantity, "thickness")


def test_om_000_and_gibson_l_00_thicknesses_are_nonstarting_unknown():
    models = _registry()
    om = models["om_000"]["construction"]
    l00 = models["gibson_l_00"]["construction"]
    _assert_unknown_nonstarting(om["top_thickness_mm"], 2.8)
    _assert_unknown_nonstarting(om["back_thickness_mm"], 2.5)
    _assert_unknown_nonstarting(om["sides_thickness_mm"], 2.2)
    _assert_unknown_nonstarting(l00["top_thickness_mm"], 2.8)
    _assert_unknown_nonstarting(l00["back_thickness_mm"], 2.5)
    _assert_unknown_nonstarting(l00["sides_thickness_mm"], 2.0)
    spec = _spec("gibson_l00.json")
    _assert_unknown_nonstarting(spec["body"]["top_thickness_mm"], 2.8)
    _assert_unknown_nonstarting(spec["body"]["back_thickness_mm"], 2.5)
    _assert_unknown_nonstarting(spec["body"]["sides_thickness_mm"], 2.0)
    wood = spec["construction"]["wood_thicknesses"]
    _assert_unknown_nonstarting(wood["top_mm"], 2.8)
    _assert_unknown_nonstarting(wood["back_mm"], 2.5)
    _assert_unknown_nonstarting(wood["sides_mm"], 2.0)


def test_j45_side_lengths_at_2_2_and_bad_thickness_is_refused():
    lengths = j45_side_lengths(2.2)
    assert lengths["outside_mm"] == pytest.approx(770.47, abs=0.01)
    assert lengths["inside_mm"] == pytest.approx(763.56, abs=0.01)
    assert lengths["mid_mm"] == pytest.approx(767.02, abs=0.01)
    assert lengths["inside_mm"] == pytest.approx(
        lengths["outside_mm"] - math.pi * 2.2, abs=1e-9
    )
    for bad in (0, -1, math.nan, math.inf, -math.inf):
        with pytest.raises(ValueError):
            j45_side_lengths(bad)


def test_j45_and_dreadnought_body_sizes_are_not_bare():
    width = j_45.MODEL_INFO["body_width_mm"]
    length = j_45.MODEL_INFO["body_length_mm"]
    assert starting_value(width, "j_45.body_width_mm") == pytest.approx(405.314)
    assert starting_value(length, "j_45.body_length_mm") == pytest.approx(511.175)
    assert any(item["value"] == 410.0 and item["starting"] is False for item in width)
    assert any(item["value"] == 510.0 and item["starting"] is False for item in length)
    dread_w = dreadnought.MODEL_INFO["body_width_mm"]
    dread_l = dreadnought.MODEL_INFO["body_length_mm"]
    assert [item["value"] for item in require_variants(dread_w, "width")] == [400.0]
    assert [item["value"] for item in require_variants(dread_l, "length")] == [510.0]
    assert dread_w[0]["provenance"] == "PLACEHOLDER"
    assert dread_l[0]["provenance"] == "PLACEHOLDER"
    assert dread_w[0]["starting"] is False
    assert dread_l[0]["starting"] is False
    for quantity in (dread_w, dread_l):
        with pytest.raises(DimensionVariantError):
            starting_value(quantity, "dreadnought body size")
    assert dreadnought.MODEL_INFO["body_size_flag"] == "PLACEHOLDER"


def _d28_variants():
    dims = _spec("martin_d28_1937.json")["dimensions"]
    names = [
        "body_length",
        "upper_bout_width",
        "lower_bout_width",
        "waist_width",
        "scale_length",
        "soundhole_diameter",
        "rosette_ring_inner",
        "rosette_ring_middle",
        "rosette_ring_outer",
        "x_brace_from_neck_end",
        "x_brace_leg_angle_to_centreline",
        "x_brace_width",
        "x_brace_from_soundhole_edge",
        "fingerboard_width_at_nut",
        "fingerboard_width_at_17_75",
        "fingerboard_width_at_fret_12",
        "bridge_pin_outer_to_outer",
        "bridge_pin_pitch",
        "plate_thickness_drawn",
    ]
    return dims, names


_PY_NAMES = {
    "body_length": "BODY_LENGTH",
    "upper_bout_width": "UPPER_BOUT",
    "lower_bout_width": "LOWER_BOUT",
    "waist_width": "WAIST",
    "scale_length": "SCALE_LENGTH",
    "soundhole_diameter": "SOUNDHOLE_DIAMETER",
}


def test_d28_variants_carry_source_and_match_the_python_module():
    dims, names = _d28_variants()
    for name in names:
        records = require_variants(dims[name], name)
        assert all(record["source"].strip() for record in records)
        if name in _PY_NAMES:
            assert getattr(d28, _PY_NAMES[name]) == records
    measured = [
        record
        for name in names
        for record in dims[name]
        if record["provenance"] == "MEASURED"
    ]
    assert measured
    assert all(ARNOLD in record["source"] for record in measured)
    assert not [
        record
        for name in names
        for record in dims[name]
        if ARNOLD in record["source"] and record["provenance"] != "MEASURED"
    ]


def test_d28_kept_values_have_two_variants_and_one_starting():
    dims, _names = _d28_variants()
    for name in ("waist_width", "body_length", "soundhole_diameter"):
        records = dims[name]
        assert len(records) == 2
        assert sum(1 for record in records if record["starting"]) == 1
    assert starting_value(dims["waist_width"], "waist") == 10.783
    assert starting_value(dims["body_length"], "body") == 20.210
    assert starting_value(dims["soundhole_diameter"], "hole") == 3.800
    assert starting_value(dims["lower_bout_width"], "lower") == 15.624
    assert starting_value(dims["upper_bout_width"], "upper") == 11.551
    assert starting_value(dims["scale_length"], "scale") == 25.402


def test_d28_era_x_and_unchanged_quantities():
    dims, _names = _d28_variants()
    era = dims["x_brace_from_soundhole_edge"]
    assert all(record["starting"] is False for record in era)
    assert all(record["provenance"] == "SOURCED_CLAIMED" for record in era)
    assert all(record["source"].startswith("secondary, forum record") for record in era)
    assert _spec("martin_d28_1937.json")["x_brace_distance_convention"] == (
        "soundhole edge to X centre"
    )
    assert dims["total_length"] == 30.4375
    assert d28.TOTAL_LENGTH == 30.4375
    assert d28.TOP_BRACE_THICKNESS_IN == 0.095
    derived = 1.750 + (2.250 - 1.750) * ((25.402 / 2.0) / 17.75)
    assert derived == pytest.approx(2.108, abs=0.001)
    assert starting_value(dims["fingerboard_width_at_fret_12"], "fb") == 2.108
    assert dims["fingerboard_width_at_fret_12"][0]["provenance"] == "DERIVED"


def test_a_bare_dimension_is_refused():
    with pytest.raises(DimensionVariantError):
        starting_value(20.0, "body_length")
    for bad in (math.nan, math.inf, -math.inf):
        record = {
            "value": bad,
            "unit": "in",
            "provenance": "MEASURED",
            "source": "non-finite control",
            "starting": True,
        }
        with pytest.raises(DimensionVariantError):
            starting_value([record], "body_length")


def test_j45_cam_programs_are_byte_identical(monkeypatch):
    import app.generators.acoustic_j45_adapter as adapter

    monkeypatch.setattr(adapter, "require_emittable_outline", lambda *args, **kwargs: None)
    setup = {
        "peck_mm": 5.0,
        "feed_xy_mm_min": 2500.0,
        "plunge_mm_min": 300.0,
        "stepdown_mm": 4.9,
        "tab_width_mm": 8.0,
    }
    for (half, direction), digest in _MOULD.items():
        program = generate_mould_half_gcode(
            half=half,
            stock_thickness_mm=19.05,
            tool_diameter_mm=6.35,
            spindle_rpm=12000,
            cut_direction=direction,
            acceptance_tolerance_mm=0.25,
            **setup,
        )
        assert hashlib.sha256(program.encode()).hexdigest() == digest
    from app.instrument_geometry.body.j45_v5 import resolve_brunel_v5

    generator = AcousticBodyGenerator.from_style(
        "j45", resolved_j45=resolve_brunel_v5(), spindle_rpm=12000,
    )
    for (kind, direction), digest in _BODY.items():
        fn = (
            generator.generate_perimeter_gcode
            if kind == "perimeter"
            else generator.generate_binding_channel_gcode
        )
        program = fn(tool_diameter_mm=6.35, cut_direction=direction)
        assert hashlib.sha256(program.encode()).hexdigest() == digest
    soundhole = generator.generate_soundhole_gcode(tool_diameter_mm=6.35)
    assert hashlib.sha256(soundhole.encode()).hexdigest() == _SOUNDHOLE


def test_row_136_stays_proposed():
    items = json.loads(
        (Path(__file__).resolve().parent / "pocket_open_items.json").read_text(encoding="utf-8")
    )["items"]
    row = next(item for item in items if item["id"] == 136)
    assert row["status"] == "PROPOSED"
    assert row["closed"] is None
