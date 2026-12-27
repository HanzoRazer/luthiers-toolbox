"""WO-TABTOP-1 (ledger row 142): a holding tab whose top reaches the stock top is refused.

Each perimeter emitter puts the tab top at -total_depth + tab_height, with Z0 at
the stock top. Reproduced on main 206afaa6: J5 stock 2.5 and 2.0 mm, the acoustic
dreadnought perimeter at depth 3.0 and 2.0 mm (tab 3.0 mm), and the Les Paul
perimeter at stock 0.125 and 0.1 in (tab 0.125 in) were all accepted, with G1 moves
at or above Z0. Equality is refused. Each emitter keeps its own refusal type
(PlannerInputError for J5 and the acoustic body, ValueError for the Les Paul).

The normal-case hashes are sha256 of the whole program on main 206afaa6, captured
before this change; the guard must not change an accepted program.
"""

from __future__ import annotations

import hashlib
import re
from types import SimpleNamespace

import pytest

from app.cam.planner_input_error import PlannerInputError
from app.generators.acoustic_body_generator import AcousticBodyGenerator
from app.generators.acoustic_j45_mould import generate_mould_half_gcode
from app.generators.lespaul_gcode.generator import LesPaulGCodeGenerator

Z_WORD = re.compile(r"\bZ(-?\d+(?:\.\d+)?)")

# The J5 test's valid job (tests/test_j45_cut_j5_mould.py); only stock varies.
J5_JOB = {
    "half": "bass",
    "tool_diameter_mm": 6.35,
    "spindle_rpm": 12000,
    "cut_direction": "conventional",
    "acceptance_tolerance_mm": 0.25,
    "peck_mm": 5.0,
    "feed_xy_mm_min": 2500.0,
    "plunge_mm_min": 300.0,
    "stepdown_mm": 4.9,
    "tab_width_mm": 8.0,
}
J5_19_05_SHA256 = "54cae0cf4dc3bf0fab91131923158507f6bb4f8adc465d2db1bce828b78768a9"
# tests/test_j45_cut_j2b_tabs.py _dreadnought_program(8), depth 10 mm, tab 3 mm.
ACOUSTIC_NORMAL_SHA256 = "07abd3ee301728d266d3b66671ba6ec1bdad0e17907e0b1eb16ad33714cb0155"
# Les Paul defaults: stock 1.75 in, tab 0.125 in, tool 2, 6 tabs, on a 10 in square.
LESPAUL_NORMAL_SHA256 = "81af858a41948e060b4a809588118f257671f8aec52885021e651fb8223f522b"
SQUARE_IN = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0), (0.0, 0.0)]


def _sha(program: str) -> str:
    return hashlib.sha256(program.encode("utf-8")).hexdigest()


def _g1_z(program: str) -> list[float]:
    out = []
    for line in program.splitlines():
        if line.split()[:1] == ["G1"]:
            match = Z_WORD.search(line)
            if match:
                out.append(float(match.group(1)))
    return out


def _j5(stock_mm: float) -> str:
    return generate_mould_half_gcode(stock_thickness_mm=stock_mm, **J5_JOB)


def _acoustic(depth_mm: float, tab_mm: float = 3.0) -> str:
    generator = AcousticBodyGenerator.from_style("dreadnought", spindle_rpm=12000)
    return generator.generate_perimeter_gcode(
        tool_diameter_mm=6.35,
        total_depth_mm=depth_mm,
        stepdown_mm=4.0,
        tab_count=8,
        tab_width_mm=15.0,
        tab_height_mm=tab_mm,
        cut_direction="climb",
    )


def _lespaul(stock_in: float, tab_in: float = 0.125) -> str:
    reader = SimpleNamespace(
        body_outline=SimpleNamespace(perimeter=40.0),
        translate_path=lambda _outline: list(SQUARE_IN),
    )
    generator = LesPaulGCodeGenerator(reader=reader, stock_thickness_in=stock_in)
    return generator.generate_body_perimeter(tool_num=2, tab_count=6, tab_height_in=tab_in)


# --- J5 mould (tab 3.0 mm; depth = stock + 0.5 mm breakthrough) ---------------

@pytest.mark.parametrize("stock_mm", [2.5, 2.0])
def test_j5_a_tab_top_at_or_above_z0_is_refused(stock_mm):
    with pytest.raises(PlannerInputError, match="tab height 3 mm must be less than"):
        _j5(stock_mm)


def test_j5_stock_2_6_is_accepted_and_every_g1_is_below_z0():
    z_values = _g1_z(_j5(2.6))
    assert z_values
    assert max(z_values) < 0.0


def test_j5_stock_19_05_is_byte_identical_to_main():
    assert _sha(_j5(19.05)) == J5_19_05_SHA256


# --- Acoustic body perimeter (mm) ---------------------------------------------

@pytest.mark.parametrize("depth_mm", [3.0, 2.0])
def test_acoustic_a_tab_top_at_or_above_z0_is_refused(depth_mm):
    with pytest.raises(PlannerInputError, match="tab height 3 mm must be less than"):
        _acoustic(depth_mm)


def test_acoustic_a_nan_tab_height_is_refused():
    """Uncheckable is not a pass: NaN compares false both ways."""
    with pytest.raises(PlannerInputError, match="tab height nan mm must be less than"):
        _acoustic(10.0, tab_mm=float("nan"))


@pytest.mark.parametrize("tab_mm", [0.0, -2.0, float("-inf")])
def test_acoustic_a_tab_height_of_zero_or_less_is_refused(tab_mm):
    """A tab of no height holds nothing, though the header would still list it."""
    with pytest.raises(PlannerInputError, match=f"tab height {tab_mm:g} mm must be less than"):
        _acoustic(10.0, tab_mm=tab_mm)


def test_acoustic_an_infinite_depth_is_refused_by_the_guard():
    """Before: OverflowError from the pass count. Now the emitter's own refusal."""
    with pytest.raises(PlannerInputError, match="total cut depth inf mm"):
        _acoustic(float("inf"))


def test_acoustic_depth_just_above_the_tab_is_accepted_below_z0():
    z_values = _g1_z(_acoustic(3.1))
    assert z_values
    assert max(z_values) < 0.0


def test_acoustic_normal_case_is_byte_identical_to_main():
    assert _sha(_acoustic(10.0)) == ACOUSTIC_NORMAL_SHA256


# --- Les Paul perimeter (inches; refusal type ValueError) ---------------------

@pytest.mark.parametrize("stock_in", [0.125, 0.1])
def test_lespaul_a_tab_top_at_or_above_z0_is_refused(stock_in):
    with pytest.raises(ValueError, match="tab height 0.125 in must be less than") as caught:
        _lespaul(stock_in)
    assert caught.type is ValueError


def test_lespaul_a_nan_tab_height_is_refused():
    """Uncheckable is not a pass: NaN compares false both ways."""
    with pytest.raises(ValueError, match="tab height nan in must be less than") as caught:
        _lespaul(1.75, tab_in=float("nan"))
    assert caught.type is ValueError


@pytest.mark.parametrize("tab_in", [0.0, -0.1, float("-inf")])
def test_lespaul_a_tab_height_of_zero_or_less_is_refused(tab_in):
    """A tab of no height holds nothing, though the header would still list it."""
    with pytest.raises(ValueError, match=f"tab height {tab_in:g} in must be less than") as caught:
        _lespaul(1.75, tab_in=tab_in)
    assert caught.type is ValueError


@pytest.mark.parametrize("stock_in", [float("inf"), float("nan")])
def test_lespaul_a_non_finite_stock_is_refused_by_the_guard(stock_in):
    """Before: OverflowError / ValueError from the pass count. Now the guard, first."""
    with pytest.raises(ValueError, match=f"total cut depth {stock_in:g} in") as caught:
        _lespaul(stock_in)
    assert caught.type is ValueError


def test_lespaul_stock_just_above_the_tab_is_accepted_below_z0():
    z_values = _g1_z(_lespaul(0.13))
    assert z_values
    assert max(z_values) < 0.0


def test_lespaul_normal_case_is_byte_identical_to_main():
    assert _sha(_lespaul(1.75)) == LESPAUL_NORMAL_SHA256


# Bools and non-numbers: True passed as 1 ("Truemm tall" in the header) and a
# string raised a bare TypeError. Both now get the emitter's own refusal.
@pytest.mark.parametrize(
    ("depth_mm", "tab_mm", "named"),
    [(10.0, True, "tab height"), (True, 0.5, "total cut depth"), (10.0, "3", "tab height")],
)
def test_acoustic_a_bool_or_non_number_is_refused(depth_mm, tab_mm, named):
    with pytest.raises(PlannerInputError, match=f"{named} must be a real number"):
        _acoustic(depth_mm, tab_mm=tab_mm)


@pytest.mark.parametrize(
    ("stock_in", "tab_in", "named"),
    [(1.75, True, "tab height"), (True, 0.125, "total cut depth"), (1.75, "0.125", "tab height")],
)
def test_lespaul_a_bool_or_non_number_is_refused(stock_in, tab_in, named):
    with pytest.raises(ValueError, match=f"{named} must be a real number") as caught:
        _lespaul(stock_in, tab_in=tab_in)
    assert caught.type is ValueError
