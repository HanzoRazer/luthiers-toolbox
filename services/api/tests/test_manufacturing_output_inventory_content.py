"""WO-0: content-based program detection in the manufacturing-output inventory.

The inventory used to find program writers by name only (path tokens, helper
names containing "gcode", a variable named gcode_lines). Three live routes
that write G-code under other names had no row at all:
/api/cam/post/post_v155, /api/v1/machines/probe/surface and /probe/corner.

Reads the committed inventory and classifies synthetic handlers. Does not
call a generator.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.ci.manufacturing_output_ast import function_node, motion_words, writes_program
from app.ci.manufacturing_output_classify import classify_route
from app.ci.manufacturing_output_walk import LiveRoute

pytestmark = pytest.mark.allow_missing_request_id

INVENTORY = Path(__file__).resolve().parents[1] / "governance" / "manufacturing_output_inventory.json"
FORMERLY_ABSENT = (
    ("POST", "/api/cam/post/post_v155"),
    ("POST", "/api/v1/machines/probe/surface"),
    ("POST", "/api/v1/machines/probe/corner"),
)


def _row(method: str, path: str) -> dict:
    rows = json.loads(INVENTORY.read_text(encoding="utf-8"))["rows"]
    matches = [row for row in rows if row["method"] == method and row["path"] == path]
    assert len(matches) == 1, (method, path, len(matches))
    return matches[0]


def _route(fn, path: str) -> LiveRoute:
    # Paths here carry no PATH_TOKENS, so only content can make a row.
    return LiveRoute("POST", path, fn.__name__, fn, None, True, "APIRoute")


def _readiness_gate(_key):
    return None


def compute_feasibility_internal(**_kwargs):
    return {}


def _approach_moves(x):
    """Module-level helper; its name carries no gcode/toolpath token."""
    out = [f"G0 X{x} Y0", "G38.2 Z-20 F100"]
    return out


def _gated_moves(x):
    _readiness_gate("probe_helper")
    return [f"G0 X{x}", f"G1 Z-{x} F300"]


def probe_inline(req):
    lines = ["G21 ; mm", "G90 ; absolute"]
    lines.append(f"G0 X{req} Y0")
    lines.append(f"G38.2 Z-20 F{req}")
    lines.append("M30 ; end program")
    return {"ok": True, "data": {"gcode": "\n".join(lines)}}


def probe_via_helper(req):
    moves = _approach_moves(req)
    return {"ok": True, "data": {"gcode": "\n".join(moves)}}


def probe_via_gated_helper(req):
    return {"data": _gated_moves(req)}


def gate_after_program(req):
    text = f"G0 X{req}\nG1 Z-1 F100"
    _readiness_gate("late_key")
    return text


def feasibility_first(req):
    compute_feasibility_internal(tool_id="t1", req=req)
    return f"G0 X{req}\nG1 Z-1 F100"


def gcode_parser(text):
    """Counts moves: G0 and G1 appear only as bare comparison words."""
    count = 0
    for word in text.split():
        if word in ("G0", "G1", "G2", "G3"):
            count += 1
    return {"moves": count, "description": "Modal drilling cycles (G81 simple, G83 peck drilling)"}


def test_formerly_absent_routes_are_emitter_rows_contained_by_readiness():
    # WO-0 found them (LIVE_UNGOVERNED); CONTAIN-19 gated them (FAIL_CLOSED).
    for method, path in FORMERLY_ABSENT:
        row = _row(method, path)
        assert row["classification"] in {"CONFIRMED_EMITTER", "CONFIRMED_DELEGATE"}, path
        assert row["containment"] == "FAIL_CLOSED", path
        assert row["authority_layer"] == "readiness", path


def test_inline_program_under_any_variable_name_is_an_emitter():
    row = classify_route(_route(probe_inline, "/api/v1/machines/probe/x"))
    assert row is not None
    assert row["classification"] == "CONFIRMED_EMITTER"
    assert row["containment"] == "LIVE_UNGOVERNED"


def test_program_helper_one_hop_is_followed_by_content():
    row = classify_route(_route(probe_via_helper, "/api/v1/machines/probe/y"))
    assert row is not None
    assert row["classification"] == "CONFIRMED_DELEGATE"
    assert row["delegates_to"] == "_approach_moves"
    assert row["containment"] == "LIVE_UNGOVERNED"


def test_helper_authority_is_composed_not_dropped():
    row = classify_route(_route(probe_via_gated_helper, "/api/v1/machines/probe/z"))
    assert row["classification"] == "CONFIRMED_DELEGATE"
    assert row["authority_key"] == '"probe_helper"' or row["authority_key"] == "probe_helper"
    assert row["containment"] == "FAIL_CLOSED"


def test_gate_after_a_content_proven_program_is_not_fail_closed():
    row = classify_route(_route(gate_after_program, "/api/v1/late"))
    assert row["classification"] == "CONFIRMED_EMITTER"
    assert row["authority_order"] == "after_generation"
    assert row["containment"] == "LIVE_UNGOVERNED"


def test_feasibility_is_an_authority_without_a_key():
    row = classify_route(_route(feasibility_first, "/api/v1/feasible"))
    assert row["authority_layer"] == "other"
    assert row["authority_key"] is None
    assert row["containment"] == "UNKNOWN"


def test_parser_words_and_prose_are_not_program_lines():
    import inspect

    source = inspect.getsource(gcode_parser)
    fn = function_node(source, "gcode_parser")
    assert motion_words(fn) == set()
    assert not writes_program(fn)
    assert classify_route(_route(gcode_parser, "/api/v1/parse")) is None


def test_one_program_word_is_not_enough():
    def single(req):
        return f"G0 X{req}"

    import inspect

    fn = function_node(inspect.getsource(single), "single")
    assert motion_words(fn) == {"G0"}
    assert not writes_program(fn)
