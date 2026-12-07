"""Directed-transform checks for LTB-DATUM-001.

Expected coordinates are written out here. They are not read back from the
implementation under test.
"""

from __future__ import annotations

import math

import pytest

from app.instrument_geometry.datum import (
    DatumContractError,
    DirectedTransform,
    Frame,
    LinearUnits,
    apply_length,
    apply_point,
    apply_vector,
    compose,
    reflection_x,
    require_valid,
    rotation,
    transformed_bulge,
    translation,
    unit_change,
)


def _frame(frame_id: str, units: LinearUnits) -> Frame:
    return Frame(frame_id, units, "neck_end_centerline", "+X", "+Y_tail")


def _bare(**overrides: object) -> DirectedTransform:
    source = _frame("src", LinearUnits.MILLIMETRE)
    destination = _frame("dst", LinearUnits.MILLIMETRE)
    values: dict[str, object] = {
        "transform_id": "bare",
        "source": source,
        "destination": destination,
        "a11": 1.0,
        "a12": 0.0,
        "a21": 0.0,
        "a22": 1.0,
        "tx": 0.0,
        "ty": 0.0,
        "declares_reflection": False,
        "applies_unit_conversion": False,
    }
    values.update(overrides)
    return DirectedTransform(**values)  # type: ignore[arg-type]


def test_each_hop_and_the_composed_mapping_use_literal_coordinates() -> None:
    inch = _frame("inch", LinearUnits.INCH)
    millimetre = _frame("mm", LinearUnits.MILLIMETRE)
    turned = _frame("turned", LinearUnits.MILLIMETRE)
    exported = _frame("export", LinearUnits.MILLIMETRE)
    to_mm = unit_change(inch, millimetre, "inch-to-mm")
    turn = rotation(millimetre, turned, 90.0, "quarter-turn")
    shift = translation(turned, exported, 5.0, -2.0, "shift")

    assert apply_point(to_mm, (3.0, 4.0)) == pytest.approx((76.2, 101.6))
    assert apply_point(turn, (76.2, 101.6)) == pytest.approx((-101.6, 76.2))
    assert apply_point(shift, (-101.6, 76.2)) == pytest.approx((-96.6, 74.2))

    mapped = compose((to_mm, turn, shift), "inch-to-export")
    assert apply_point(mapped, (3.0, 4.0)) == pytest.approx((-96.6, 74.2))
    assert apply_vector(mapped, (3.0, 4.0)) == pytest.approx((-101.6, 76.2))
    assert apply_length(mapped, 5.0) == pytest.approx(127.0)
    assert apply_vector(shift, (1.0, 0.0)) == pytest.approx((1.0, 0.0))


def test_reflection_reverses_bulge_and_a_turn_does_not() -> None:
    left = _frame("left", LinearUnits.MILLIMETRE)
    right = _frame("right", LinearUnits.MILLIMETRE)
    mirror = reflection_x(left, right, "mirror-x")
    assert transformed_bulge(0.25, mirror) == pytest.approx(-0.25)
    turned = rotation(left, right, 90.0, "turn")
    assert transformed_bulge(0.25, turned) == pytest.approx(0.25)


def test_nonfinite_and_singular_transforms_are_rejected() -> None:
    with pytest.raises(DatumContractError) as nonfinite:
        require_valid(_bare(a11=math.nan))
    assert nonfinite.value.code == "nonfinite"
    with pytest.raises(DatumContractError) as singular:
        require_valid(_bare(a11=0.0, a22=0.0))
    assert singular.value.code == "singular"


def test_reflection_must_be_declared_and_a_false_declaration_fails() -> None:
    with pytest.raises(DatumContractError) as undeclared:
        require_valid(_bare(a11=-1.0, declares_reflection=False))
    assert undeclared.value.code == "undeclared_reflection"
    with pytest.raises(DatumContractError) as false_flag:
        require_valid(_bare(declares_reflection=True))
    assert false_flag.value.code == "false_reflection"


def test_broken_reversed_and_double_converted_chains_are_rejected() -> None:
    millimetre = _frame("mm", LinearUnits.MILLIMETRE)
    other = _frame("other", LinearUnits.MILLIMETRE)
    inch = _frame("inch", LinearUnits.INCH)
    back = _frame("mm-again", LinearUnits.MILLIMETRE)
    first = translation(millimetre, other, 1.0, 0.0, "forward")
    disconnected = translation(_frame("elsewhere", LinearUnits.MILLIMETRE), back, 0.0, 1.0, "elsewhere")
    with pytest.raises(DatumContractError) as broken:
        compose((first, disconnected), "broken")
    assert broken.value.code == "broken_chain"

    returning = translation(other, millimetre, -1.0, 0.0, "back")
    with pytest.raises(DatumContractError) as reversed_chain:
        compose((first, returning), "reversed")
    assert reversed_chain.value.code == "reversed_chain"

    to_mm = unit_change(inch, millimetre, "to-mm")
    to_inch = unit_change(millimetre, _frame("inch-2", LinearUnits.INCH), "to-inch")
    with pytest.raises(DatumContractError) as doubled:
        compose((to_mm, to_inch), "doubled")
    assert doubled.value.code == "double_conversion"


def test_a_shear_cannot_carry_a_length_or_a_bulge() -> None:
    shear = _bare(a12=0.5)
    require_valid(shear)
    with pytest.raises(DatumContractError) as length_error:
        apply_length(shear, 10.0)
    assert length_error.value.code == "nonuniform"
    with pytest.raises(DatumContractError) as bulge_error:
        transformed_bulge(0.2, shear)
    assert bulge_error.value.code == "nonuniform"


# --- finite inputs that overflow (PR #506 hardening) ------------------------

MM = LinearUnits.MILLIMETRE


@pytest.mark.parametrize(
    ("label", "call"),
    [
        # 1e308 + 1e308 overflows to inf.
        ("point", lambda: apply_point(translation(_frame("a", MM), _frame("b", MM), 1e308, 0.0, "t"), (1e308, 0.0))),
        # A 45-degree turn of (1.5e308, 1.5e308) has x-component 0 and y-component 2.12e308 > max float.
        ("vector", lambda: apply_vector(rotation(_frame("a", MM), _frame("b", MM), 45.0, "r"), (1.5e308, 1.5e308))),
        # 25.4 * 1e307 = 2.54e308 > max float.
        ("length", lambda: apply_length(unit_change(_frame("a", LinearUnits.INCH), _frame("b", MM), "in-mm"), 1e307)),
    ],
)
def test_finite_input_that_overflows_is_refused(label: str, call) -> None:
    with pytest.raises(DatumContractError) as caught:
        call()
    assert caught.value.code == "nonfinite"
    assert f"{label} result" in str(caught.value)


def test_large_finite_results_still_pass() -> None:
    """Control: the result check refuses only non-finite values."""
    moved = apply_point(translation(_frame("a", MM), _frame("b", MM), 1e307, 0.0, "t"), (1e307, 0.0))
    assert moved == (2e307, 0.0)
    assert apply_length(unit_change(_frame("a", LinearUnits.INCH), _frame("b", MM), "in-mm"), 1e306) == pytest.approx(2.54e307)
