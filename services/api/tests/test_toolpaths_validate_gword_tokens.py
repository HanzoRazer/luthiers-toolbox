"""
R7A.1 (INV-037 XFER-037-03): G-words are classified semantically by token, not substring.

Before the fix, ``_is_linear`` was ``"G1" in ln or "G01" in ln``, so G10/G17/G18/G19
counted as cutting moves and valid programs failed with "missing feed rate".
``_is_rapid`` had the same shape (``"G0" in ln``), so G01/G02/G03/G04 counted as rapids.

Owner invariant: fixing false-positive motion recognition must not reduce the set of
genuine cutting motions subjected to safety validation. G2/G3 arcs (padded or not,
spaced or compact) are cutting moves: their end points, including helical Z, reach the
bounds and the depth-vs-stock check, and they are subject to the feed-on-cut check.
"""

import pytest

from app.cam.preflight_gate import PreflightConfig, preflight_validate
from app.saw_lab import toolpaths_validate_service as tvs
from app.saw_lab.toolpaths_validate_service import validate_gcode_static

_HEADER = "G21\nG90\nM3 S18000\nG0 Z10\n"
_FOOTER = "G0 Z10\nM5\n"


def _validate(body: str):
    return validate_gcode_static(gcode_text=_HEADER + body + _FOOTER)


def _preflight(body: str, stock_mm: float):
    return preflight_validate(_HEADER + body + _FOOTER, PreflightConfig(stock_thickness_mm=stock_mm))


def _feed_errors(result):
    errors = result["errors"] if isinstance(result, dict) else result.errors
    return [e for e in errors if "missing feed rate" in e]


def _depth_errors(result):
    return [e for e in result.errors if e.startswith("CRITICAL: Cut depth")]


# --- classification table -------------------------------------------------

@pytest.mark.parametrize("line, kind", [
    ("G0 X1", "RAPID"), ("G00 X1", "RAPID"), ("G00X1", "RAPID"),
    ("G1 X1", "LINEAR"), ("G01 X1", "LINEAR"), ("G01X10Z-5", "LINEAR"),
    ("G2 X1 I1 J0", "ARC_CW"), ("G02X1I1J0", "ARC_CW"),
    ("G3 X1 I1 J0", "ARC_CCW"), ("G03X1I1J0", "ARC_CCW"),
    ("G17", "PLANE_SELECTION"), ("G18", "PLANE_SELECTION"), ("G19", "PLANE_SELECTION"),
    ("G10 L2 P1 X0", "NON_MOTION_COMMAND"), ("G4 P2", "NON_MOTION_COMMAND"),
    ("G04 P2", "NON_MOTION_COMMAND"),
])
def test_classification(line, kind):
    assert tvs.classify_g_words(line) == [getattr(tvs, kind)]


def test_classification_of_several_words_on_one_line():
    assert tvs.classify_g_words("G17 G1 X10") == [tvs.PLANE_SELECTION, tvs.LINEAR]


# --- non-motion words are not cutting motion ------------------------------

@pytest.mark.parametrize("word", ["G17", "G18", "G19", "G10"])
def test_non_motion_g_word_alone_is_not_cutting_motion(word):
    result = _validate(f"{word}\n")
    assert _feed_errors(result) == []
    assert result["summary"]["stats"]["g1_count"] == 0
    assert result["ok"] is True


def test_g10_with_coordinates_is_not_a_move():
    result = _validate("G10 L2 P1 X-500 Y-500 Z-100\n")
    assert _feed_errors(result) == []
    assert result["summary"]["bounds"]["min_x"] is None
    assert result["summary"]["bounds"]["min_z"] == 10.0  # header/footer rapids only


def test_g17_with_g1_in_comment_is_ignored():
    result = _validate("G17 (G1 X99)\n; G1 X99\n")
    assert result["summary"]["stats"]["g1_count"] == 0
    assert _feed_errors(result) == []


# --- linear moves: spaced and compact, depth inspected --------------------

@pytest.mark.parametrize("move", ["G1 X10 Z-5 F300", "G01X10Z-5F300"])
def test_linear_cutting_move_depth_inspected(move):
    result = _validate(move + "\n")
    assert result["summary"]["stats"]["g1_count"] == 1
    assert result["summary"]["bounds"]["min_z"] == -5.0

    blocked = _preflight(move + "\n", stock_mm=3.0)
    assert blocked.ok is False
    assert len(_depth_errors(blocked)) == 1


@pytest.mark.parametrize("move", ["G1 X10 Y5", "G01 X10 Y5", "G1X10Y5", "G17 G1 X10"])
def test_linear_move_without_feed_is_still_caught(move):
    result = _validate(move + "\n")
    assert result["summary"]["stats"]["g1_count"] == 1
    assert len(_feed_errors(result)) == 1


def test_g1_with_feed_is_linear():
    result = _validate("G1 X10 Y5 F1200\n")
    assert result["summary"]["stats"]["g1_count"] == 1
    assert _feed_errors(result) == []


# --- arcs: spaced and compact, padded and not, depth inspected ------------

_ARCS = [
    "G2 X10 Y0 Z-5 I5 J0 F300",
    "G02 X10 Y0 Z-5 I5 J0 F300",
    "G2X10Y0Z-5I5J0F300",
    "G02X10Y0Z-5I5J0F300",
    "G3 X10 Y0 Z-5 I5 J0 F300",
    "G03 X10 Y0 Z-5 I5 J0 F300",
    "G3X10Y0Z-5I5J0F300",
    "G03X10Y0Z-5I5J0F300",
]


@pytest.mark.parametrize("arc", _ARCS)
def test_arc_is_a_cutting_move_and_its_depth_is_inspected(arc):
    body = "G0 X0 Y0\nG1 Z-1 F300\n" + arc + "\n"
    result = _validate(body)
    assert result["summary"]["bounds"]["min_z"] == -5.0
    assert result["summary"]["bounds"]["max_x"] == 10.0
    assert result["summary"]["stats"]["g0_count"] == 3  # not counted as a rapid
    assert not any("Rapid (G0)" in w for w in result["warnings"])

    blocked = _preflight(body, stock_mm=3.0)
    assert blocked.ok is False
    assert len(_depth_errors(blocked)) == 1


@pytest.mark.parametrize("arc", ["G2 X10 Y0 I5 J0", "G03X10Y0I5J0"])
def test_arc_without_feed_fails_feed_on_cut(arc):
    result = _validate("G0 X0 Y0\n" + arc + "\n")
    errors = _feed_errors(result)
    assert len(errors) == 1
    assert "Cutting move (G2)" in errors[0] or "Cutting move (G3)" in errors[0]


def test_arc_end_point_updates_modal_position():
    result = _validate("G0 X0 Y0\nG1 Z-2 F300\nG02 X40 Y0 I20 J0\nG1 Y10\n")
    bounds = result["summary"]["bounds"]
    assert bounds["max_x"] == 40.0  # the G1 Y10 carries X40 from the arc end point
    assert bounds["max_y"] == 10.0


def test_dwell_is_not_a_move():
    result = _validate("G04 X1\n")
    assert result["summary"]["bounds"]["min_x"] is None


# --- owner acceptance witnesses (INV-037 lead reproduction) ---------------

_HELICAL_PROGRAM = """G21
G90
G17
M3 S12000
G0 Z5
G0 X0 Y0
G1 Z-10 F300
G02 X10 Y0 Z-{depth} I5 J0 F300
G1 X0 Y0 F300
G0 Z5
M5
M30
"""


def test_padded_helical_arc_exceeding_stock_is_blocked():
    result = preflight_validate(_HELICAL_PROGRAM.format(depth=40), PreflightConfig(stock_thickness_mm=30.0))
    assert result.ok is False
    assert any(
        e.startswith("CRITICAL: Cut depth 40.00mm exceeds stock thickness 30.00mm") for e in result.errors
    )


def test_valid_padded_arc_within_stock_passes():
    result = preflight_validate(_HELICAL_PROGRAM.format(depth=20), PreflightConfig(stock_thickness_mm=30.0))
    assert result.ok is True, result.errors
    assert result.errors == []
    assert result.summary["bounds"]["min_z"] == -20.0


@pytest.mark.parametrize("stock_mm", [40.0, 44.45, 60.0, 100.0])
def test_flying_v_control_cavity_has_no_false_missing_feed(stock_mm):
    """INV-037 acceptance: the program's G17 line no longer reads as a feedless G1."""
    from app.cam.flying_v import generate_control_cavity_toolpath, load_flying_v_spec

    gcode = generate_control_cavity_toolpath(load_flying_v_spec("original_1958"))
    result = preflight_validate(gcode, PreflightConfig(stock_thickness_mm=stock_mm))
    assert _feed_errors(result) == []
