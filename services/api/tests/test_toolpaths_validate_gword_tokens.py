"""
R7A.1 (INV-037 XFER-037-03): G-words are classified by token, not substring.

Before the fix, ``_is_linear`` was ``"G1" in ln or "G01" in ln``, so G10/G17/G18/G19
counted as cutting moves and valid programs failed with "missing feed rate".
``_is_rapid`` had the same shape (``"G0" in ln``), so G01/G02/G03/G04 counted as rapids.
"""

import pytest

from app.saw_lab.toolpaths_validate_service import validate_gcode_static

_HEADER = "G21\nG90\nM3 S18000\nG0 Z10\n"
_FOOTER = "G0 Z10\nM5\n"


def _validate(body: str):
    return validate_gcode_static(gcode_text=_HEADER + body + _FOOTER)


def _feed_errors(result):
    return [e for e in result["errors"] if "missing feed rate" in e]


@pytest.mark.parametrize("word", ["G17", "G18", "G19", "G10"])
def test_non_motion_g_word_alone_is_not_a_linear_move(word):
    result = _validate(f"{word}\n")
    assert _feed_errors(result) == []
    assert result["summary"]["stats"]["g1_count"] == 0
    assert result["ok"] is True


def test_g10_with_coordinates_is_not_a_move():
    result = _validate("G10 L2 P1 X-500 Y-500 Z-100\n")
    assert _feed_errors(result) == []
    assert result["summary"]["stats"]["g1_count"] == 0
    assert result["summary"]["bounds"]["min_x"] is None


def test_g1_with_feed_is_linear():
    result = _validate("G1 X10 Y5 F1200\n")
    assert result["summary"]["stats"]["g1_count"] == 1
    assert _feed_errors(result) == []


def test_g1_without_feed_is_still_caught():
    result = _validate("G1 X10 Y5\n")
    assert result["summary"]["stats"]["g1_count"] == 1
    assert len(_feed_errors(result)) == 1


def test_g01_is_still_linear():
    result = _validate("G01 X10 Y5\n")
    assert result["summary"]["stats"]["g1_count"] == 1
    assert len(_feed_errors(result)) == 1


def test_compact_g1_is_still_linear():
    result = _validate("G1X10Y5\n")
    assert result["summary"]["stats"]["g1_count"] == 1
    assert len(_feed_errors(result)) == 1


def test_g1_after_modal_word_on_same_line_is_linear():
    result = _validate("G17 G1 X10\n")
    assert result["summary"]["stats"]["g1_count"] == 1
    assert len(_feed_errors(result)) == 1


def test_g0_and_g00_are_rapids():
    result = validate_gcode_static(gcode_text="G21\nG90\nM3 S1000\nG0 Z10\nG00 X5\nM5\n")
    assert result["summary"]["stats"]["g0_count"] == 2
    assert result["summary"]["stats"]["g1_count"] == 0


@pytest.mark.parametrize("word", ["G01", "G02", "G03", "G04"])
def test_zero_padded_non_rapid_is_not_a_rapid(word):
    result = _validate(f"G1 Z-3 F300\n{word} X10 Y0 I5 J0 F800\n")
    assert result["summary"]["stats"]["g0_count"] == 2  # header + footer only
    assert not any("Rapid (G0)" in w for w in result["warnings"])


def test_g17_in_comment_or_with_g1_in_comment_is_ignored():
    result = _validate("G17 (G1 X99)\n; G1 X99\n")
    assert result["summary"]["stats"]["g1_count"] == 0
    assert _feed_errors(result) == []


@pytest.mark.parametrize("stock_mm", [40.0, 44.45, 60.0, 100.0])
def test_flying_v_control_cavity_has_no_false_missing_feed(stock_mm):
    """INV-037 acceptance: the program's G17 line no longer reads as a feedless G1."""
    from app.cam.flying_v import generate_control_cavity_toolpath, load_flying_v_spec
    from app.cam.preflight_gate import PreflightConfig, preflight_validate

    gcode = generate_control_cavity_toolpath(load_flying_v_spec("original_1958"))
    result = preflight_validate(gcode, PreflightConfig(stock_thickness_mm=stock_mm))
    assert [e for e in result.errors if "missing feed rate" in e] == []
