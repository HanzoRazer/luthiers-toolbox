"""WO-GCODE-COMMENT-2: runtime text cannot end a G-code comment or start a line (ledger row 155).

GRBL and LinuxCNC end a comment at the first ')'. #606 fixed templates that nest
parentheses; this order covers the values interpolated into comment templates.
A value with ')' ends the comment early and the rest of the line is code; a value
with a line break starts a new line of code. gcode_comment (app/util/gcode/comment.py)
now also turns every character str.splitlines() breaks on into a space.

Claim, and no more: for every comment the shape-(c) detector covers, no runtime
text can end the comment or start a new line.

Shape (c): an f-string with a comment-shaped line (split on '\\n'; stripped,
starts '(' and ends ')') that holds at least one interpolation whose format spec
is not a constant standard number format (NUMBER_SPEC: no 'c', no fill other than
space or 0, no nested {..}). The rule is syntactic: {len(points)} and {i + 1}
count, {x:.3f} does not. It cannot see types: an object with its own __format__
can return any text for a number spec, and the detector does not catch that.
Such an f-string must not exist; the text goes through gcode_comment instead.
It scans services/api/app and scripts/ with #606's skips (string arguments
to re.compile/match/search/sub/findall/fullmatch, f-strings nested in another
f-string). Non-G-code hits are pinned in PINNED_C by file path,
exact literal text and occurrence count, with a reason; any other hit is red.

Not seen by the detector: comments built with '+', .format() or '%' (a grep on
e81c8683 found none in G-code emitters; the only '"(" +' builders are
gcode_comment and its three script copies).
"""

from __future__ import annotations

import ast
import asyncio
import hashlib
import re
from types import SimpleNamespace

import pytest

# One copy of #606's detector helpers and of the harnesses, imported bare as
# test_output_sweep.py imports _output_sweep (pytest.ini puts tests/ on the path).
import _gcode_comment_harness as harness  # noqa: E402
from test_wo_gcode_comment_1 import API, REPO, _regex_args, scanned_files  # noqa: E402

HOLE = "\x00"
ATTACKS = ["a) G0 Z-50 (b", "c\nG0 Z-60"]
HARMLESS = "harmless"


# T1 -------------------------------------------------------------------------


def _line_breaks() -> list[str]:
    """Every character str.splitlines() breaks on (computed, not copied)."""
    return [c for c in map(chr, range(0x110000)) if len(f"a{c}b".splitlines()) == 2]


def test_the_breaks_are_the_ten_listed_in_the_order():
    assert "".join(_line_breaks()) == "\n\x0b\x0c\r\x1c\x1d\x1e\x85\u2028\u2029"


@pytest.mark.parametrize("brk", _line_breaks(), ids=lambda c: f"U+{ord(c):04X}")
def test_gcode_comment_flattens_every_line_break(brk):
    from app.util.gcode.comment import gcode_comment

    out = gcode_comment(f" c{brk}G0 Z-60 ")
    assert out == "( c G0 Z-60 )"
    assert len(out.splitlines()) == 1


def test_gcode_comment_keeps_a_closing_value_inside_one_comment():
    from app.util.gcode.comment import gcode_comment

    assert gcode_comment(" a) G0 Z-50 (b ") == "( a] G0 Z-50 [b )"


@pytest.mark.parametrize("text", [" Tool: T1 - 1/4in end mill ", "", "x", " ⌀6.35mm ── ° "])
def test_text_without_brackets_or_breaks_is_unchanged(text):
    from app.util.gcode.comment import gcode_comment

    assert gcode_comment(text) == f"({text})"


# T7 -------------------------------------------------------------------------

SCRIPTS = [REPO / "scripts" / f"generate_{n}_full_build.py" for n in ("explorer", "les_paul", "smart_guitar")]
T1_INPUTS = [" a) G0 Z-50 (b ", " c\nG0 Z-60 ", "", " Tool: Ball (6.350mm) "] + [
    f"x{c}y" for c in "\n\x0b\x0c\r\x1c\x1d\x1e\x85\u2028\u2029"
]


def _script_helper(path):
    """The script's own _gcode_comment and the module-level names it reads, nothing else."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_gcode_comment")
    used = {n.id for n in ast.walk(fn) if isinstance(n, ast.Name)}
    deps = [
        n for n in tree.body
        if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id in used for t in n.targets)
    ]
    ns: dict = {}
    exec(compile(ast.Module(body=deps + [fn], type_ignores=[]), str(path), "exec"), ns)
    return ns["_gcode_comment"]


@pytest.mark.parametrize("path", SCRIPTS, ids=lambda p: p.stem)
def test_script_copy_matches_the_shared_helper(path):
    from app.util.gcode.comment import gcode_comment

    local = _script_helper(path)
    assert [local(t) for t in T1_INPUTS] == [gcode_comment(t) for t in T1_INPUTS]


# T2 -------------------------------------------------------------------------


NUMBER_SPEC = re.compile(r"^([ 0]?[<>=^])?[-+ ]?#?0?\d*[,_]?(\.\d+)?[bdeEfFgGnoxX%]$")


def _numeric(value: ast.FormattedValue) -> bool:
    """A constant standard number format: no 'c', no fill but space or 0, no nested {..}."""
    parts = value.format_spec.values if value.format_spec else []
    if not parts or not all(isinstance(v, ast.Constant) for v in parts):
        return False
    return NUMBER_SPEC.match("".join(str(v.value) for v in parts)) is not None


NUM_HOLE = "\x01"  # a numeric-formatted interpolation


def _hit_text(node: ast.JoinedStr) -> str | None:
    """The literal text ('{}' per interpolation) if any line of the f-string is a shape-(c) hit.

    The literal is split on '\\n' and each line tested on its own, so a multi-line
    f-string that holds several comments is checked comment by comment.
    """
    parts = []
    for v in node.values:
        if isinstance(v, ast.Constant):
            parts.append(str(v.value))
        else:
            parts.append(NUM_HOLE if _numeric(v) else HOLE)
    text = "".join(parts)
    for line in text.split("\n"):
        stripped = line.strip()
        if HOLE in stripped and stripped[:1] == "(" and stripped[-1:] == ")":
            return text.replace(HOLE, "{}").replace(NUM_HOLE, "{}")
    return None


def _parse(path, overrides):
    source = overrides.get(path)
    try:
        return ast.parse(source if source is not None else path.read_text(encoding="utf-8"))
    except (SyntaxError, UnicodeDecodeError, ValueError):
        return None  # listed by test_wo_gcode_comment_1 (UNPARSEABLE), never skipped there


def scan_c(files, overrides: dict | None = None) -> list[tuple[str, int, str]]:
    """Shape-(c) hits as (path, line, literal text with each interpolation as '{}')."""
    overrides = overrides or {}
    hits = []
    for path in files:
        tree = _parse(path, overrides)
        if tree is None:
            continue
        skip = _regex_args(tree)
        skip |= {id(v) for n in ast.walk(tree) if isinstance(n, ast.JoinedStr) for v in n.values}
        for node in ast.walk(tree):
            if isinstance(node, ast.JoinedStr) and id(node) not in skip:
                text = _hit_text(node)
                if text is not None:
                    hits.append((path.relative_to(REPO).as_posix(), node.lineno, text))
    return sorted(hits)


# Not G-code, pinned by file path and exact literal text, with occurrence count.
PINNED_C = {
    ("scripts/_gen_species_md.py", " (*{}*)"): (1, "Markdown species table, not G-code"),
    ("scripts/ci/wait_for_api_ready.py", "(log {} is empty)"): (1, "CI log message, not G-code"),
    ("scripts/ci/wait_for_api_ready.py", "(could not read log {}: {})"): (1, "CI log message, not G-code"),
    ("scripts/convert_vtdb_to_machine_tools.py", "     (Upload {})"): (1, "console print, not G-code"),
    ("services/api/app/cam/review_queue_readiness_evidence.py", " ({})"): (1, "evidence message text, not G-code"),
    ("services/api/app/cam/runtime_capabilities/exceptions.py", " ({})"): (1, "exception message text, not G-code"),
    ("services/api/app/rmos/runs_v2/diff.py", " (+{} more)"): (1, "run-diff summary text, not G-code"),
    ("services/api/app/routers/headstock/dxf_export.py", " ({})"): (1, "species note in DXF export text, not G-code"),
}


def unpinned_c(hits):
    seen: dict = {}
    out = []
    for hit in hits:
        key = (hit[0], hit[2])
        seen[key] = seen.get(key, 0) + 1
        if key not in PINNED_C or seen[key] > PINNED_C[key][0]:
            out.append(hit)
    return out


def test_no_comment_template_interpolates_unsanitised_text():
    assert unpinned_c(scan_c(scanned_files())) == []


def test_every_shape_c_pin_still_matches_its_site():
    hits = {(h[0], h[2]) for h in scan_c(scanned_files())}
    assert sorted(set(PINNED_C) - hits) == []


# T5 (detector) --------------------------------------------------------------


def test_a_new_unsanitised_comment_in_an_emitter_is_red():
    emitter = API / "app/cam/drilling/peck_cycle.py"
    source = emitter.read_text(encoding="utf-8") + '\nNEW = f"( Tool: {NEW} )"\n'
    bad = unpinned_c(scan_c([emitter], overrides={emitter: source}))
    assert [h[2] for h in bad] == ["( Tool: {} )"]


def test_one_more_copy_of_a_pinned_text_in_a_pinned_file_is_red():
    pinned = API / "app/routers/headstock/dxf_export.py"
    source = pinned.read_text(encoding="utf-8") + '\nNEW = f" ({NEW})"\n'
    bad = unpinned_c(scan_c([pinned], overrides={pinned: source}))
    assert [h[2] for h in bad] == [" ({})"]


def test_a_multi_line_literal_is_checked_line_by_line():
    emitter = API / "app/cam/drilling/peck_cycle.py"
    src = (
        'A = f"( op {op} )\\n( Status: {status} )\\n"\n'
        'B = f"G0 X{x}\\n( Z = {z:.3f} )\\n"\n'
        'C = f"G0 Z5\\n( Holes: {n} )"\n'
    )
    texts = [h[2] for h in scan_c([emitter], overrides={emitter: src})]
    assert texts == ["( op {} )\n( Status: {} )\n", "G0 Z5\n( Holes: {} )"]


def test_a_numeric_format_is_not_a_hit_and_a_bare_call_is():
    probe = API / "app/cam/drilling/peck_cycle.py"
    src = 'A = f"( Z = {z:.3f} )"\nB = f"( Holes: {len(h)} )"\n'
    assert [h[2] for h in scan_c([probe], overrides={probe: src})] == ["( Holes: {} )"]


@pytest.mark.parametrize(
    ("template", "hit"),
    [
        ("( Key: {code:c} )", True),  # format(41, "c") == ")"
        ("( Pad: {n:{fill}d} )", True),  # fill ")>3" gives "))5"
        ("( When: {t:%A %d} )", True),  # a date spec is free text
        ("( D: {x:.3f} )", False),
        ("( N: {i:03d} )", False),
        ("( P: {p:>8.2f} )", False),
        ("( Pct: {r:.1%} )", False),
    ],
)
def test_only_a_constant_standard_number_format_is_not_a_hit(template, hit):
    probe = API / "app/cam/drilling/peck_cycle.py"
    src = f"A = f{template!r}\n"
    assert bool(scan_c([probe], overrides={probe: src})) is hit


# T3 -------------------------------------------------------------------------
# Free-text sites, each driven at the function (gated routes are not called over
# HTTP). Every output line must be blank, the same as with a harmless value, or
# differ only inside one well-formed comment; no Z-50 / Z-60 outside parentheses.

_COMMENT = re.compile(r"\([^()]*\)")


def _code(line: str) -> str:
    return line.split("(", 1)[0]


def assert_contained(harmless: str, attacked: str) -> None:
    h, a = harmless.splitlines(), attacked.splitlines()
    assert len(a) == len(h), "a value added or removed a line"
    for hl, al in zip(h, a):
        if al == hl or not al.strip():
            continue
        assert _code(al) == _code(hl), (hl, al)
        rest = al[len(_code(al)):].strip()
        assert rest.count("(") == 1 and rest.count(")") == 1 and rest.endswith(")"), al
    for al in a:
        code = _COMMENT.sub("", al)
        assert "Z-50" not in code and "Z-60" not in code, al


def _post_processor(v):
    from app.cam.post_processor import PostProcessor, ToolSpec

    return "\n".join(PostProcessor().tool_change(tool=ToolSpec(tool_number=3, name=v)))


def _peck(v, canned=True):
    from app.cam.drilling.peck_cycle import DrillConfig, DrillHole, PeckDrill

    holes = [DrillHole(x=0.0, y=0.0, label=v), DrillHole(x=10.0, y=0.0, label=v)]
    return PeckDrill(holes, DrillConfig(use_canned_cycle=canned)).generate_gcode()


def _cam_adapter(v):
    from app.rmos.operations.cam_adapter import CamRoughingAdapter

    intent = {"job": {"name": v}, "tool": {"tool_id": v, "number": 1}, "params": {}}
    return CamRoughingAdapter().generate_gcode(intent, {})[0]


def _saw_adapter(v):
    from app.rmos.operations.saw_adapter import SawToolAdapter

    intent = {"job": {"name": v}, "tool": {"tool_id": v}, "params": {}}
    return SawToolAdapter().generate_gcode(intent, {})[0]


def _saw_lab(v):
    from app.services.saw_lab_gcode_emit_service import export_execution_gcode

    store = {
        "exec": {"kind": "saw_batch_execution", "payload": {
            "batch_label": v, "children": [{"artifact_id": "op1"}], "summary": {"ok_count": 1}}},
        "op1": {"kind": "saw_batch_op_toolpaths", "status": "OK", "payload": {
            "op_id": v, "toolpaths": {"moves": [
                {"code": "G0", "x": 0.0, "y": 0.0, "z": 5.0},
                {"code": "G1", "x": 10.0, "y": 0.0, "z": -1.0, "f": 300.0}]}}},
    }
    return export_execution_gcode(batch_execution_artifact_id="exec", read_artifact=store.__getitem__)["gcode"]


def _saw_lab_no_toolpaths(v):
    from app.services.saw_lab_gcode_emit_service import export_op_toolpaths_gcode

    art = {"kind": "saw_batch_op_toolpaths", "status": v, "payload": {"op_id": v, "toolpaths": {}}}
    return export_op_toolpaths_gcode(op_toolpaths_artifact_id="op1", read_artifact=lambda _i: art)["gcode"]


def _materials(v):
    from app.core.rmos_gcode_materials import emit_rosette_gcode_with_materials, emit_segment_with_params

    plan = {"segments": [{"type": "line", "x1": 0, "y1": 0, "x2": 10, "y2": 0, "material_index": 0}]}
    family = {"materials": [{"key": "m", "type": "wood", "species": v}]}
    rosette = emit_rosette_gcode_with_materials(plan, family, {"feed_rate_mm_min": 500})
    seg = emit_segment_with_params({"type": v}, {"cam_profile_id": v, "feed_rate_mm_min": 500})
    return rosette + "\n" + "\n".join(seg)


def _helical(v):
    from app.cam.routers.toolpath.helical_router import HelicalReq, helical_gcode

    req = HelicalReq(cx=0.0, cy=0.0, radius_mm=6.0, z_target_mm=-3.0)
    return helical_gcode(req.model_copy(update={"direction": v}))["gcode"]


def _body(stream) -> str:
    async def read():
        return b"".join([c if isinstance(c, bytes) else c.encode() async for c in stream.body_iterator])

    return asyncio.run(read()).decode("utf-8")


def _stub_project_route(monkeypatch, module, name):
    monkeypatch.setattr(module, "_readiness_gate", lambda *_a, **_k: None)
    monkeypatch.setattr(module, "_get_project_or_404", lambda *_a, **_k: SimpleNamespace(name=name))
    monkeypatch.setattr(module, "_parse_design_state_or_422", lambda *_a, **_k: {})


@pytest.fixture
def flying_v_route(monkeypatch):
    import importlib

    mod = importlib.import_module("app.routers.cam.guitar.body_gcode_router")

    def run(v):
        _stub_project_route(monkeypatch, mod, v)
        return _body(mod.generate_flying_v_body_gcode(
            project_id="p", operations="pickup", variant="original_1958", principal=None, db=None))

    return run


SITES = {
    "post_processor.tool_change(tool.name)": _post_processor,
    "peck_cycle canned (hole label)": _peck,
    "peck_cycle expanded (hole label)": lambda v: _peck(v, canned=False),
    "cam_adapter (job name, tool id)": _cam_adapter,
    "saw_adapter (job name, tool id)": _saw_adapter,
    "saw_lab (batch label, op id)": _saw_lab,
    "saw_lab no toolpaths (op id, status; two-comment literal)": _saw_lab_no_toolpaths,
    "rmos_gcode_materials (species, profile id, segment type)": _materials,
    "helical_router (direction)": _helical,
}


@pytest.mark.parametrize("attack", ATTACKS, ids=["closing-paren", "line-break"])
@pytest.mark.parametrize("site", list(SITES))
def test_runtime_text_stays_inside_one_comment(site, attack):
    assert_contained(SITES[site](HARMLESS), SITES[site](attack))


@pytest.mark.parametrize("attack", ATTACKS, ids=["closing-paren", "line-break"])
# routers/neck/gcode_router.py is converted but not driven: its handler fails on a
# relative import (L249, four dots) before any line is written. Ledger row added.
@pytest.mark.parametrize("route", ["flying_v_route"])
def test_gated_route_text_stays_inside_one_comment(route, attack, request):
    run = request.getfixturevalue(route)
    assert_contained(run(HARMLESS), run(attack))


# T5 (helper) ----------------------------------------------------------------


def test_reverting_the_line_break_rule_turns_t1_and_t3_red(monkeypatch):
    import app.util.gcode.comment as comment

    monkeypatch.setattr(comment, "_TABLE", {ord("("): "[", ord(")"): "]"})
    assert len(comment.gcode_comment(" c\nG0 Z-60 ").splitlines()) == 2
    with pytest.raises(AssertionError):
        assert_contained(_peck(HARMLESS), _peck("c\nG0 Z-60"))


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


# T4 -------------------------------------------------------------------------
# Default-input output of every touched emitter the harnesses reach, pinned on
# e81c8683: line count and sha256[:16] of the whole program with timestamp lines
# dropped (tests/_gcode_comment_harness.py). No default value carries a
# parenthesis or a line break, so nothing visible changes (D6).

T4_PINS = {
    "saw_lab_no_toolpaths": (3, "ac94c689e8cf8cac"),
    "acoustic_binding_channel": (83, "6ea1e8acbcf2cb90"),
    "acoustic_perimeter": (199, "07abd3ee301728d2"),
    "acoustic_soundhole": (38, "421ca302f05f1971"),
    "binding_channel": (34, "8c2848df5fd4180e"),
    "binding_corner_miter": (39, "053e159835b3d76b"),
    "bridge_export_dxf": (106, "f26298aaf46c6c34"),
    "cam_adapter": (68, "96e52f4b3877b29a"),
    "cantilever_armrest": (162, "fe02c58833fca731"),
    "carving_pipeline_finishing": (277165, "d4c72738aafec145"),
    "fhole": (5195, "e55630767ef0e4c3"),
    "floyd_rose": (139, "81e323e8c684dcbf"),
    "flying_v_body_route": (944, "e8b01b6a0b331ca7"),
    "flying_v_control_cavity": (418, "4b143066c75aaeb3"),
    "flying_v_neck_pocket": (143, "731d2ee56713f0c8"),
    "flying_v_pickup": (369, "adf1562626952419"),
    "fret_slots_cam": (38, "f8985d59e57ea1ae"),
    "fret_slots_export": (138, "1fb6a5fc636c8c77"),
    "geometry_metadata_comment": (1, "e3b0c44298fc1c14"),
    "helical": (12, "2d983f6821a6fb23"),
    "j45_mould": (8456, "54cae0cf4dc3bf0f"),
    "lespaul_perimeter": (400, "81af858a41948e06"),
    "lespaul_pockets_drilling": (306, "12d33bfbfe2022fa"),
    "modal_cycles": (9, "0ac6022da10c2494"),
    "neck_headstock_full": (833, "0826ce4c8dedea38"),
    "neck_orchestrator": (1934, "8ccd3558f291ec2b"),
    "neck_profile_carving": (1601, "57ff7bbcb056b711"),
    "neck_truss_fret": (267, "a243b15bc0801668"),
    "om_purf_03_neck": (26, "75e64053a11011c1"),
    "om_purf_03_second_pass": (23, "5137c4e86b743d8b"),
    "om_purf_08_probe": (88, "d641ab628f502774"),
    "peck_canned": (20, "fcb2575251b74602"),
    "peck_expanded": (39, "01fe6ac33373ad23"),
    "pocket_program": (16, "0960015a66535930"),
    "polygon_offset": (64, "bfc42c6f09ce63bd"),
    "post_processor": (13, "6fa8fb040cf97ab4"),
    "post_processor_tool_change": (16, "0bd8af7832db5c38"),
    "probe_patterns": (418, "1262bba253604fb3"),
    "profile_toolpath": (134, "bbc04964e63748cd"),
    "purfling_ledge": (26, "d15bc40f3ab2ba0e"),
    "radius_dish": (34158, "09d0bf66cc469699"),
    "retract_simple": (34, "83549a4f3e37503c"),
    "rmos_materials": (16, "dd5876c3915a208b"),
    "rosette_cnc_exporter": (27, "12099f752e2d6a06"),
    "saw_adapter": (20, "3b7e7e4c38f4b83c"),
    "saw_generator": (40, "dcdabd0dc9f5c7e9"),
    "saw_lab_export": (9, "c477636ff671cf91"),
    "surface_carving_roughing": (21885, "f96625573b4ff741"),
    "vcarve": (33, "3ca465b2172bd584"),
}


@pytest.mark.parametrize("name", sorted(T4_PINS))
def test_default_output_is_byte_identical_to_base(name):

    out = harness.normalise(harness._join(harness.HARNESSES[name]()))
    assert (len(out.split("\n")), _sha(out)) == T4_PINS[name]


def test_every_harness_is_pinned():

    assert sorted(harness.HARNESSES) == sorted(T4_PINS)
