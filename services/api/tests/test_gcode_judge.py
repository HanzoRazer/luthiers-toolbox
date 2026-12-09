"""The judge must be able to fail. One good program, then one fault at a time."""
import pytest

from _gcode_judge import judge_pocket, read_program

BOX = [(0, 0), (20, 0), (20, 20), (0, 20)]
ASK = dict(boundary=BOX, tool_d=6.0, margin=0.0, z_final=-4.0, stepdown=2.0, feed_xy=1000.0, feed_z=300.0)


def _ring(a):
    b = 20 - a
    return [(a, a), (b, a), (b, b), (a, b), (a, a)]


def _good():
    out = ["G21", "G90", "G17", "G0 Z5", "M3 S18000", "G4 P2"]
    for z in (-2, -4):
        for a in (3, 6, 9):
            pts = _ring(a)
            out += ["G0 Z5", f"G0 X{pts[0][0]} Y{pts[0][1]}", f"G1 Z{z} F300"]
            out += [f"G1 X{x} Y{y} F1000" for x, y in pts[1:]]
    return "\n".join(out + ["G0 Z5", "M5", "M30"]) + "\n"


def test_good_program_passes():
    assert judge_pocket(_good(), **ASK) == []


FAULTS = {
    "missing pass": (lambda t: t.replace("G1 Z-2 F300", "G1 Z-4 F300"), "depths"),
    "too deep": (lambda t: t.replace("Z-4", "Z-5"), "deeper than"),
    "plunge at XY feed": (lambda t: t.replace("F300", "F1000"), "plunge feeds"),
    "wrong XY feed": (lambda t: t.replace("F1000", "F1200"), "cutting feeds"),
    "outside wall": (lambda t: t.replace("G1 X17 Y3 ", "G1 X18 Y3 "), "outside the pocket"),
    "unclosed ring": (lambda t: t.replace("G1 X3 Y3 F1000\n", ""), "cleared"),
    "pass left out at one depth": (lambda t: t.replace("G1 X17 Y3 F1000", "G0 Z5", 1), "Z-2.0: cleared"),
    "rapid at depth": (lambda t: t.replace("G1 X17 Y17", "G0 X17 Y17"), "rapid below Z0"),
    "spindle off": (lambda t: t.replace("M3 S18000\n", ""), "spindle off"),
    "inch then mm": (lambda t: "G20\n" + t, "unit code changed"),
    "no units": (lambda t: t.replace("G21\n", ""), "before any unit code"),
    "no feed": (lambda t: t.replace(" F300", "").replace(" F1000", ""), "no feed rate"),
    "after end": (lambda t: t + "M5\nM30\n", "after program end"),
    "no end": (lambda t: t.replace("M30\n", ""), "no M2/M30"),
    "canned cycle": (lambda t: t.replace("M5", "G83 X5 Y5 Z-3 R5 Q1 F100\nM5"), "not supported by GRBL"),
    "bad arc": (lambda t: t.replace("M5", "G0 X5 Y5\nG1 Z-2 F300\nG2 X9 Y5 I1 J0 F1000\nG0 Z5\nM5"), "off its circle"),
    "unmodelled": (lambda t: t.replace("G90", "G91"), "INCONCLUSIVE"),
    "unreadable": (lambda t: t.replace("M5", "O<x> call\nM5"), "unreadable"),
}


@pytest.mark.parametrize("name", FAULTS)
def test_each_fault_is_caught(name):
    break_it, expect = FAULTS[name]
    text = break_it(_good())
    assert text != _good(), "the mutation did nothing"
    found = judge_pocket(text, **ASK)
    assert any(expect in f for f in found), found


def test_xy_given_on_separate_lines_is_known():
    """POCKET-R8a2: the headstock program sets Y, then X, on separate lines."""
    prog = read_program("G21\nG90\nM3 S1\nG0 Z5\nG0 Y-11\nG0 X-26\nG1 Z-2 F100\nG0 Z5\nM30\n")
    assert not [f for f in prog.faults if "before XY" in f], prog.faults


def test_only_y_known_still_cuts_before_xy_is_known():
    prog = read_program("G21\nG90\nM3 S1\nG0 Z5\nG0 Y-11\nG1 Z-2 F100\nG0 Z5\nM30\n")
    assert any("cuts before XY is known" in f for f in prog.faults), prog.faults


def test_arc_bulge_is_swept_not_chorded():
    prog = read_program("G21\nG90\nM3 S1\nG0 Z5\nG0 X0 Y0\nG1 Z-1 F100\nG3 X10 Y0 I5 J0 F100\nG0 Z5\nM30\n")
    assert not prog.faults
    assert min(s.b[1] for s in prog.segs) == pytest.approx(-5, abs=0.01)
