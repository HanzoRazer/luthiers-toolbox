"""WO-GCODE-COMMENT-1: text inside G-code comment parentheses is sanitised (ledger row 62).

GRBL and LinuxCNC end a comment at the first ')'. A nested '(' ')' or a ')' in
runtime text turns the rest of the line into code. Every comment wrapper now
goes through app.util.gcode.comment.gcode_comment, which turns inner '(' ')'
into '[' ']'.

The static detector below guards exactly two shapes, and claims no more:
  (a) a comment-shaped literal (stripped, one line, starts '(' and ends ')')
      whose literal text nests '(' or ')';
  (b) a pure wrapper: an f-string whose literal text is only '(', ')' and
      spaces around one or more interpolations.
It scans services/api/app and scripts/ (outside app/util/gcode/comment.py) and
skips string arguments to re.compile/match/search/sub/findall/fullmatch. Seven
hits that are not G-code (regex patterns, message text) are pinned in PINNED by
file path and exact literal text with a reason, never by line number; any other
hit, or one more occurrence of a pinned text, is red. Files that do not parse
are listed (UNPARSEABLE), never skipped. It does not catch values interpolated
into other comment templates; the output sweep is the runtime witness for swept
routes.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

API = Path(__file__).resolve().parents[1]
REPO = API.parents[1]
SCAN_ROOTS = (API / "app", REPO / "scripts")
HELPER = API / "app" / "util" / "gcode" / "comment.py"
RE_FUNCS = {"compile", "match", "search", "sub", "findall", "fullmatch"}
HOLE = "\x00"  # stands for an interpolated value


def _literal(node: ast.AST) -> tuple[str, int] | None:
    """Literal text (interpolations as HOLE) and interpolation count, or None."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value, 0
    if isinstance(node, ast.JoinedStr):
        parts, holes = [], 0
        for value in node.values:
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                parts.append(value.value)
            else:
                parts.append(HOLE)
                holes += 1
        return "".join(parts), holes
    return None


def _regex_args(tree: ast.AST) -> set[int]:
    skip: set[int] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "re"
            and node.func.attr in RE_FUNCS
        ):
            for arg in node.args:
                skip.update(id(n) for n in ast.walk(arg))
    return skip


def _shape(text: str, holes: int, is_fstring: bool) -> str | None:
    stripped = text.strip()
    if "\n" in stripped or len(stripped) < 2:
        return None
    if not (stripped.startswith("(") and stripped.endswith(")")):
        return None
    inner = stripped[1:-1].replace(HOLE, "")
    if "(" in inner or ")" in inner:
        return "a"
    if is_fstring and holes and set(text.replace(HOLE, "")) <= {"(", ")", " "}:
        return "b"
    return None


def scan(files, overrides: dict | None = None) -> dict[str, list]:
    """{'a': [(path, line, text)], 'b': [...], 'unparsed': [path]}; paths from the repo root.

    ``text`` is the literal text with each interpolation shown as ``{}``. A file
    that does not parse cannot be checked; it is listed, never skipped.
    ``overrides`` maps a Path to source text to scan instead of the file on disk.
    """
    overrides = overrides or {}
    found: dict[str, list] = {"a": [], "b": [], "unparsed": []}
    for path in files:
        rel = path.relative_to(REPO).as_posix()
        source = overrides.get(path)
        try:
            if source is None:
                source = path.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=str(path))
        except (SyntaxError, UnicodeDecodeError, ValueError):
            found["unparsed"].append(rel)
            continue
        skip = _regex_args(tree)
        inside_fstring = {
            id(v) for n in ast.walk(tree) if isinstance(n, ast.JoinedStr) for v in n.values
        }
        for node in ast.walk(tree):
            if id(node) in skip or id(node) in inside_fstring:
                continue
            got = _literal(node)
            if got is None:
                continue
            shape = _shape(got[0], got[1], isinstance(node, ast.JoinedStr))
            if shape:
                found[shape].append((rel, node.lineno, got[0].replace(HOLE, "{}")))
    return {k: sorted(v) for k, v in found.items()}


# Hits that are not G-code, pinned by file path and exact literal text (never by
# line number), each with how often that text occurs in that file. Any other
# hit, or one more occurrence of a pinned text, is red.
PINNED = {
    ("scripts/audit_phantom_imports.py",
     r"(try:\s*\n\s*from[^\n]+as\s+(\w+)[^\n]*\nexcept[^:]*:[^\n]*\n(?:\s+[^\n]*\n)*?\s+\2\s*=\s*None\n?)"):
        (1, "regex pattern stored in a variable, not G-code"),
    ("scripts/ci/check_art_studio_scope.py",
     r"(?<![a-zA-Z])(headstock|neck_pocket|tuner_hole|pin_hole|truss_rod)(?![a-zA-Z])"):
        (1, "regex pattern in a list, not G-code"),
    ("scripts/ci/check_art_studio_scope.py",
     r"(?<![a-zA-Z])(tuners?|string\s*tension|saddle|bridge_pin)(?![a-zA-Z])"):
        (1, "regex pattern in a list, not G-code"),
    ("scripts/ci/check_art_studio_scope.py",
     r"(?<![a-zA-Z])bridge[_\s]*(geometry|placement|position)(?![a-zA-Z])"):
        (1, "regex pattern in a list, not G-code"),
    ("services/api/app/cam/runtime_capabilities/exceptions.py", " ({})"):
        (1, "exception message text, not G-code"),
    ("services/api/app/cam/review_queue_readiness_evidence.py", " ({})"):
        (1, "evidence message text, not G-code"),
    ("services/api/app/routers/headstock/dxf_export.py", " ({})"):
        (1, "species note in DXF export text, not G-code"),
}


def unpinned(found) -> dict[str, list]:
    """Hits not covered by PINNED: an unpinned (path, text), or more than its pinned count."""
    out: dict[str, list] = {}
    for shape in ("a", "b"):
        seen: dict = {}
        out[shape] = []
        for hit in found[shape]:
            key = (hit[0], hit[2])
            seen[key] = seen.get(key, 0) + 1
            if key not in PINNED or seen[key] > PINNED[key][0]:
                out[shape].append(hit)
    return out


def scanned_files():
    for root in SCAN_ROOTS:
        for path in sorted(root.rglob("*.py")):
            if path != HELPER:
                yield path


# T1 -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("inner", "expected"),
    [
        (" Tool: Ball (6.350mm) ", "( Tool: Ball [6.350mm] )"),
        ("a", "(a)"),
        ("", "()"),
        ("((x))", "([[x]])"),
    ],
)
def test_gcode_comment_brackets_inner_parentheses(inner, expected):
    from app.util.gcode.comment import gcode_comment

    assert gcode_comment(inner) == expected


# T2 -------------------------------------------------------------------------


# Files with no line breaks at all (not valid Python, imported by nothing).
# They cannot be checked, so they are pinned here: a new one turns this red.
# Ledger: the open-items row added with WO-GCODE-COMMENT-1.
UNPARSEABLE = [
    "services/api/app/cam_core/geometry/advanced_offset.py",
    "services/api/app/core/pipeline_handoff.py",
    "services/api/app/models/tool_db.py",
    "services/api/app/util/cam_notifier.py",
    "services/api/app/util/template_engine.py",
]


def test_detector_finds_no_nested_comment_literal_and_no_bare_wrapper():
    found = scan(scanned_files())
    assert unpinned(found) == {"a": [], "b": []}
    assert found["unparsed"] == UNPARSEABLE


def test_every_pin_still_matches_its_site():
    found = scan(scanned_files())
    hits = {(h[0], h[2]) for shape in ("a", "b") for h in found[shape]}
    assert sorted(set(PINNED) - hits) == []


@pytest.mark.parametrize(
    "extra",
    ['\nNEW = f" ({NEW})"\n', '\nNEW = "( Tool: Ball (6.35mm) )"\n'],
    ids=["same-text-as-the-pin", "different-text"],
)
def test_a_new_offending_literal_in_a_pinned_file_is_red(extra):
    pinned = REPO / "services/api/app/routers/headstock/dxf_export.py"
    source = pinned.read_text(encoding="utf-8") + extra
    bad = unpinned(scan(scanned_files(), overrides={pinned: source}))
    rel = pinned.relative_to(REPO).as_posix()
    assert [h for shape in ("a", "b") for h in bad[shape] if h[0] == rel]


def test_detector_can_fail_on_a_file_under_app(tmp_path):
    probe = API / "app" / "_wo_gcode_comment_1_probe.py"
    assert not probe.exists()
    probe.write_text(
        'A = "( Tool: Ball (6.35mm) )"\nB = f"( {A} )"\n', encoding="utf-8"
    )
    try:
        found = scan(scanned_files())
    finally:
        probe.unlink()
    rel = probe.relative_to(REPO).as_posix()
    bad = unpinned(found)
    assert (rel, 1, "( Tool: Ball (6.35mm) )") in bad["a"]
    assert (rel, 2, "( {} )") in bad["b"]


# T4 -------------------------------------------------------------------------
# Each harness reaches a fixed site. Inputs come from existing tests or module
# defaults (the Les Paul pocket/drilling reader is hand-built: no DXF reaches
# those lines). Pinned on c036c2e0: line count and the sha256 (first 16 hex) of
# every line's code part, the text before its first '('. Only comment text may
# change; "Generated:" timestamp lines are dropped.


def _neck():
    from app.cam.neck import NeckPipeline, NeckPipelineConfig
    return NeckPipeline(NeckPipelineConfig()).generate().get_gcode()


def _profile():
    from app.cam.neck import ProfileCarvingGenerator, NeckPipelineConfig
    r = ProfileCarvingGenerator(NeckPipelineConfig()).generate_roughing().gcode_lines
    f = ProfileCarvingGenerator(NeckPipelineConfig()).generate_finishing().gcode_lines
    return list(r) + list(f)


def _flying_v(pickup="both"):
    from app.cam.flying_v import load_flying_v_spec, generate_pickup_cavity_toolpath
    return generate_pickup_cavity_toolpath(load_flying_v_spec(), pickup=pickup)


def _floyd():
    from app.instrument_geometry.bridge.floyd_rose_tremolo import floyd_rose_routing_gcode
    return floyd_rose_routing_gcode(647.7, 548.0, "standard")


def _fhole():
    from app.cam.fhole import create_benedetto_17_fhole_config, FHoleToolpathGenerator
    return FHoleToolpathGenerator(create_benedetto_17_fhole_config()).generate().get_gcode()


def _vcarve():
    from app.cam.vcarve import VCarveToolpath, VCarveConfig
    from app.cam.vcarve.toolpath import MLPath
    return VCarveToolpath([MLPath(points=[(0, 0), (10, 0), (10, 10)])], VCarveConfig()).generate_gcode()


def _lp_perimeter():
    from types import SimpleNamespace
    from app.generators.lespaul_gcode.generator import LesPaulGCodeGenerator
    sq = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0), (0.0, 0.0)]
    rd = SimpleNamespace(body_outline=SimpleNamespace(perimeter=40.0), translate_path=lambda _o: list(sq))
    return LesPaulGCodeGenerator(reader=rd, stock_thickness_in=1.75).generate_body_perimeter(
        tool_num=2, tab_count=6, tab_height_in=0.125)


def _lp_pockets():
    from types import SimpleNamespace
    from app.generators.lespaul_dxf_reader import ExtractedPath
    from app.generators.lespaul_gcode.generator import LesPaulGCodeGenerator
    sq = [(0.0, 0.0), (3.0, 0.0), (3.0, 2.0), (0.0, 2.0), (0.0, 0.0)]
    bounds = {"min_x": 0.0, "max_x": 3.0, "min_y": 0.0, "max_y": 2.0}
    rd = SimpleNamespace(
        paths={n: [ExtractedPath(n, sq, True, 10.0, 6.0, bounds)] for n in ("Neck Mortise", "Cover Recess")},
        origin_offset=(0.0, 0.0), translate_path=lambda p: list(p.points),
        body_outline=SimpleNamespace(perimeter=40.0), doc=None)
    g = LesPaulGCodeGenerator(reader=rd)
    g.generate_pocket("Neck Mortise", 1, 0.75, "OP20: Neck Pocket Rough")
    g.generate_cover_recess(tool_num=2, depth_in=0.125)
    return g.generate_drilling_operation([{"x": 1.0, "y": 2.0, "diameter": 0.25}], 3, 0.5,
                                         "OP63: Screw Pilot Holes (#8)")


def _strat(tmp_path):
    from app.generators.stratocaster_body_generator import StratocasterBodyGenerator
    return Path(StratocasterBodyGenerator().generate(str(tmp_path / "strat.nc"))).read_text(encoding="utf-8")


def _post_processor():
    from app.cam.post_processor import PostProcessor
    pp = PostProcessor()
    return pp.program_header(program_name="Test Program (v2)") + pp.comment("Test (x)")


def _rmos_posts():
    from app.rmos.posts.base import render_gcode, render_comment
    from app.rmos.moves import rapid, linear
    mv = [rapid(z=5), rapid(x=0, y=0), linear(z=-5, f=200), linear(x=100, y=0, f=1000)]
    return [render_gcode(mv, dialect="mach3", program_comment="Test Program (a)"),
            render_gcode(mv, dialect="haas", program_comment="Test Program"),
            render_comment("hello (x)", "parentheses")]


def _saw(comment="SAW OPERATION"):
    from app.cam_core.gcode.saw_gcode_generator import generate_saw_gcode
    from app.cam_core.gcode.gcode_models import SawGCodeRequest, SawToolpath
    return generate_saw_gcode(SawGCodeRequest(
        op_type="slice", toolpaths=[SawToolpath(points=[(0, 0), (100, 0)])], total_depth_mm=3.0,
        doc_per_pass_mm=1.0, feed_ipm=60, plunge_ipm=20, program_comment=comment)).gcode


def _materials():
    from app.core.rmos_gcode_materials import emit_segment_with_params
    return emit_segment_with_params(
        {"type": "arc", "x1": 0.0, "y1": 10.0, "x2": 10.0, "y2": 0.0, "cx": 0.0, "cy": 0.0},
        {"feed_rate_mm_min": 500, "notes": "Material: maple (wood)"})


def _fret_export():
    from app.schemas.cam_fret_slots import FretSlotExportRequest
    from app.calculators.fret_slots_export import export_fret_slots
    return export_fret_slots(FretSlotExportRequest(
        scale_length_mm=648.0, fret_count=22, nut_width_mm=42.0, heel_width_mm=56.0,
        slot_depth_mm=2.0, slot_width_mm=0.6)).gcode


def _neck_headstock():
    from app.generators.neck_headstock_generator import NeckGCodeGenerator
    from app.generators.neck_headstock_config import NeckDimensions
    return NeckGCodeGenerator(NeckDimensions()).generate_truss_rod_channel()


def _neck_parts():
    from app.cam.neck import TrussRodChannelGenerator, FretSlotGenerator, NeckPipelineConfig
    return (list(TrussRodChannelGenerator(NeckPipelineConfig()).generate().gcode_lines)
            + list(FretSlotGenerator(NeckPipelineConfig()).generate().gcode_lines))


def _carving():
    from app.cam.carving import SurfaceCarvingGenerator, GraduationMap, create_benedetto_17_config
    c = create_benedetto_17_config()
    return SurfaceCarvingGenerator(c, GraduationMap.create_parametric(c.graduation_map)).generate_roughing().gcode_lines


def _saw_lab():
    from app.services.saw_lab_gcode_emit_service import emit_gcode_from_moves
    return emit_gcode_from_moves([
        {"code": "G0", "x": 0.0, "y": 0.0, "z": 5.0, "comment": "Move to cut 1 approach"},
        {"code": "G1", "z": -3.0, "f": 300.0, "comment": "Plunge for cut 1 (x)"}])


def _radius_dish():
    from app.routers.radius_dish_router import generate_radius_dish_gcode, RadiusDishRequest
    q = RadiusDishRequest(radius_ft=25.0)
    return generate_radius_dish_gcode(
        radius_mm=q.resolved_radius_mm(), dish_width_mm=q.dish_width_mm, dish_length_mm=q.dish_length_mm,
        ball_nose_dia_mm=q.ball_nose_dia_mm, stepover_mm=q.stepover_mm, feed_mm_min=q.feed_mm_min,
        plunge_mm_min=q.plunge_mm_min, safe_z_mm=q.safe_z_mm, finish_allowance_mm=q.finish_allowance_mm,
        roughing_stepover_mm=q.roughing_stepover_mm, spindle_rpm=q.spindle_rpm, units=q.units,
        include_roughing=q.include_roughing)


HARNESS = {  # name: (harness, lines, code-part sha256[:16]) on c036c2e0
    "neck_orchestrator": (_neck, 1934, "023030b8c076563e"),
    "profile_carving": (_profile, 1601, "964f471c6cbdf998"),
    "flying_v": (_flying_v, 369, "909bcf9608aa31b9"),
    "floyd_rose": (_floyd, 139, "8c53750784dab851"),
    "fhole": (_fhole, 5195, "4d2685fe0a0d51b5"),
    "vcarve": (_vcarve, 33, "15d03e25cbe1ef62"),
    "lespaul_perimeter": (_lp_perimeter, 400, "ac9ca1dbc5d9f8ea"),
    "lespaul_pockets_drilling": (_lp_pockets, 306, "50c45e0e2edac8d5"),
    "stratocaster": (_strat, 9118, "b1ff32258a7ee602"),
    "post_processor": (_post_processor, 13, "0165ccda1d3ae9fb"),
    "rmos_posts": (_rmos_posts, 24, "5f4f962efa3e0f51"),
    "saw_generator": (_saw, 40, "2ea8351536273432"),
    "rmos_materials": (_materials, 3, "69edab1c9ba67c76"),
    "fret_slots_export": (_fret_export, 138, "ca735f5416fb6b1b"),
    "neck_headstock": (_neck_headstock, 96, "9e37000f9669e05c"),
    "neck_truss_fret": (_neck_parts, 267, "8d066872d81733b7"),
    "surface_carving": (_carving, 21885, "0b6d1dbbdf46ea20"),
    "saw_lab_emit": (_saw_lab, 2, "3bfe5a42d27201ff"),
    "radius_dish": (_radius_dish, 34158, "013b20d187ba02b5"),
}


def _lines(out) -> list[str]:
    if isinstance(out, (list, tuple)):
        out = "\n".join(out)
    return [l for l in str(out).split("\n") if not l.lstrip("(; ").startswith("Generated:")]


def _nested(line: str) -> bool:
    """True when a '(' opens inside an open comment (GRBL/LinuxCNC end it at the first ')')."""
    open_ = False
    for ch in line:
        if ch == "(":
            if open_:
                return True
            open_ = True
        elif ch == ")":
            open_ = False
    return False


def _code_sha(lines) -> str:
    import hashlib
    return hashlib.sha256("\n".join(l.split("(", 1)[0].rstrip() for l in lines).encode()).hexdigest()[:16]


@pytest.mark.parametrize("name", list(HARNESS))
def test_fixed_emitter_has_no_nested_comment_and_unchanged_code(name, tmp_path):
    fn, count, code_sha = HARNESS[name]
    lines = _lines(fn(tmp_path) if name == "stratocaster" else fn())
    assert [l for l in lines if _nested(l)] == []
    assert len(lines) == count
    assert _code_sha(lines) == code_sha


# T5 -------------------------------------------------------------------------


def test_flying_v_pickup_text_with_parentheses_stays_one_comment():
    header = _lines(_flying_v(pickup="custom (rev B)"))[0]
    assert header == "(Flying V 1958 - Pickup Cavities [custom [rev B]])"


def test_saw_program_comment_cannot_close_the_comment_and_emit_motion():
    lines = _lines(_saw(comment="x) G0 Z-50 ("))
    assert "( x] G0 Z-50 [ )" in lines
    assert not any("Z-50" in l.split("(", 1)[0] for l in lines)
    assert [l for l in lines if _nested(l)] == []


def test_rmos_render_comment_brackets_inner_parentheses():
    from app.rmos.posts.base import render_comment

    assert render_comment("x) G0 Z-50 (", "parentheses") == "(x] G0 Z-50 [)"


def test_fanuc_output_is_byte_identical_to_base():
    """rmos/posts/fanuc.py _render_comment now calls gcode_comment; it already bracketed
    inner parentheses, so the whole program (timestamp line dropped) is unchanged."""
    import hashlib
    from app.rmos.posts.fanuc import render

    out = render(
        {"segments": [{"name": "Rosette ring (outer)", "moves": [
            {"type": "rapid", "x": 0.0, "y": 0.0}, {"type": "linear", "x": 10.0, "y": 0.0, "z": -1.0}]}]},
        {"tool": {"number": 2, "description": "1/8 in (3.175mm) downcut"},
         "material": {"name": "maple (hard)"}},
        program_comment="Rosette (test)")
    lines = _lines(out)
    assert [l for l in lines if _nested(l)] == []
    assert len(lines) == 21
    assert hashlib.sha256("\n".join(lines).encode()).hexdigest()[:16] == "0ea5700b6b2fe037"
