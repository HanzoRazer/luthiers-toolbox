#!/usr/bin/env python3
"""
Fail-open id-substitution ratchet (ORDER-P1-R4A, INV-037 Phase 1, scope item 9).

Scans services/api/app/ on instrument-geometry paths for sites where an unknown
instrument / model / style / variant / preset id silently receives a default
(`TABLE.get(style, TABLE["dreadnought"])`, `except KeyError: style = DEFAULT`,
`body_style: str = "dreadnought"` request defaults, ...).

The scanner is the INV-037 Stage 2 census scanner (cfo_static.py, AST-based, not
grep), vendored verbatim below; only its id-substitution findings (relevance
"id" / "id_lookup") are ratcheted. The baseline is the set of sites that remained
after ORDER-P1-R4A removed the fail-open resolutions; a NEW site fails the check.
Resolved sites only print a note (regenerate the baseline to lock them in).

Usage:
    python scripts/governance/check_fail_open_id_substitution.py
    python scripts/governance/check_fail_open_id_substitution.py --write-baseline

The baseline key is file::function::pattern::key::default (line numbers are not
part of the key, so moving code does not read as a new site).

Exit codes:
    0 - no new id-substitution site
    1 - new id-substitution site(s) found
"""
from __future__ import annotations

import argparse
import ast
import collections
import json
import os
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
API_ROOT = REPO_ROOT / "services" / "api"
BASELINE_PATH = Path(__file__).resolve().parent / "fail_open_id_substitution_baseline.json"
ID_RELEVANCE = ("id", "id_lookup")

# ============================================================================================
# Vendored from INV-037 artifacts/PASS2/stage2/scripts/cfo_static.py (census scanner).
# Keep in sync by re-vendoring; do not hand-edit the detection logic.
# ============================================================================================

# --- vocabulary -------------------------------------------------------------------------------------------------
# strong: tokens that only make sense as instrument dimensions
STRONG = re.compile(
    r"scale_len|scale_length|scalelength|\bscale_mm|nut_w|nut_width|heel_w|heel_width|fret_count|num_frets|n_frets|"
    r"frets\b|bout|waist|body_len|body_width|body_w\b|body_h\b|body_thick|body_depth|body_length|rim_depth|"
    r"neck_angle|neck_depth|neck_thick|neck_width|neck_len|neck_pocket|headstock|soundhole|sound_hole|bridge_pos|"
    r"bridge_loc|saddle|pickup|cavity|pocket|tenon|string_spacing|string_spread|e_to_e|"
    r"top_thick|back_thick|side_thick|side_depth|upper_bout|lower_bout|body_join|join_fret|tail_depth|"
    r"neck_block|end_block|endblock|horn|control_cav|route_depth|route_width|route_length|tailpiece|"
    r"fretboard|fingerboard|board_thick|board_width|arch_height|carve|binding|kerf|brace|rosette|outline",
    re.I)
# weak: generic dimension words -- kept only on a geometry path (see GEOM_PATH)
WEAK = re.compile(r"(^|_)(width|length|depth|height|thickness|radius|diameter|dia|angle|spacing|offset)(_|$)|_mm$|_in$|"
                  r"^(w|h|l|d)_mm$|^length$|^width$", re.I)
# machining / non-instrument parameters -- excluded even if they match
MACHINING = re.compile(
    r"feed|rpm|spindle|stepover|step_over|stepdown|step_down|plunge|safe_z|retract|rapid|clearance|tolerance|tol\b|"
    r"resolution|dpi|timeout|chip|flute|tool_d|tool_dia|tool_r|tool_width|bit_|cutter|endmill|end_mill|kerf_width_saw|"
    r"blade|saw|margin_px|pixel|px\b|_px|font|stroke|padding|canvas|zoom|dash|arrow|text_height|label|"
    r"epsilon|eps\b|ramp|lead_in|lead_out|helix|pitch_mm_thread|dwell|coolant|tab_|tabs_|stock_margin|"
    r"segment|sample|samples|step\b|n_points|num_points|max_iter|iterations|smoothing|simplif|threshold|"
    r"confidence|score|weight_|rate|price|cost|hours|labor|minutes|seconds|volume_ml|temperature|humidity|"
    r"moisture|density|modulus|tension|frequency|hz\b|db\b|gauge|velocity|accel", re.I)
# variables that hold an instrument / style / type id (used when the lookup key is a variable, not a literal)
ID_VAR = re.compile(r"(style|model|variant|preset|instrument|body_type|body_shape|shape|profile|headstock|spec_name|"
                    r"guitar|family|template|kind|_type\b|^type$|_key\b|^key$|sh_type)", re.I)
# receivers that are id-keyed lookup tables
TABLE = re.compile(r"(PRESETS|STYLES|SPECS|_MAP$|^MAP$|TABLE|DEFAULTS|DIAMETERS|FRACTION|_BY_|REGISTRY|CATALOG|"
                   r"TEMPLATES|OUTLINES|DIMENSIONS|_DIMS|PROFILES|CONFIGS|VARIANTS|_SPEC$|METADATA|TARGETS|LIMITS|"
                   r"presets|styles|specs|_map$|outlines|variants|profiles|templates|dims$|targets)")
# id-like keys whose literal-string default is a silent instrument substitution
ID_KEY = re.compile(r"^(style|body_style|body_type|model|model_id|instrument|instrument_type|instrument_id|variant|"
                    r"preset|preset_id|spec_name|guitar_type|body_shape|shape|template|family)$", re.I)

# Directory / file tokens that put a file on an instrument-geometry path
GEOM_PATH = re.compile(
    r"instrument_geometry/|/generators/|routers/instruments/|routers/instrument|instruments/|/calculators/|"
    r"cam/guitar|cam/routers/fret|cam/flying_v|cam/neck|cam/headstock|cam/acoustic|cam/body|cam/profiling|"
    r"cam/binding|cam/soundhole|cam/fret|cam/bridge|cam/archtop|cam/rosette|routers/cam/guitar|guitar|neck|"
    r"body|fret|soundhole|bridge|binding|archtop|acoustic|electric|strat|les_paul|flying_v|explorer|smart_guitar|"
    r"headstock|kerf|bracing|brace|blueprint|vectoriz|pickup|cavity|outline|instrument|luthier", re.I)
# packages that are not instrument geometry even when a word matches
NON_GEOM_PATH = re.compile(
    r"^app/(auth|business|ai|ai_|vision|telemetry|governance|rmos/(runs|analytics|ledger)|saw_lab|machines|"
    r"art_studio/services/ai|observability|security|billing|pricing|workflow/state|agent)|/tests?/|__pycache__", re.I)

EXC_NAMES = {"KeyError", "FileNotFoundError", "ValueError", "TypeError", "AttributeError", "LookupError", "IndexError",
             "Exception", "OSError", "IOError", "ImportError", "ModuleNotFoundError", "JSONDecodeError", "BaseException",
             "ValidationError", "StopIteration"}


def lit_value(n):
    """Return a python value for a numeric / string literal node (incl. unary minus), else sentinel."""
    if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)) and not isinstance(n.value, bool):
        return n.value
    if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub) and isinstance(n.operand, ast.Constant) \
            and isinstance(n.operand.value, (int, float)) and not isinstance(n.operand.value, bool):
        return -n.operand.value
    return None


def is_num(n):
    return lit_value(n) is not None


def is_str(n):
    return isinstance(n, ast.Constant) and isinstance(n.value, str)


def has_num_literal(n):
    return any(is_num(x) for x in ast.walk(n))


def src(n, lines):
    try:
        return ast.unparse(n)[:160]
    except Exception:
        return "?"


def name_of_target(t):
    if isinstance(t, ast.Name):
        return t.id
    if isinstance(t, ast.Attribute):
        return t.attr
    if isinstance(t, ast.Subscript) and is_str(t.slice):
        return t.slice.value
    return None


class Parents(ast.NodeVisitor):
    def __init__(self):
        self.parent = {}

    def generic_visit(self, node):
        for c in ast.iter_child_nodes(node):
            self.parent[c] = node
        super().generic_visit(node)


def enclosing(node, parent, types):
    p = parent.get(node)
    while p is not None and not isinstance(p, types):
        p = parent.get(p)
    return p


def fn_name(node, parent):
    f = enclosing(node, parent, (ast.FunctionDef, ast.AsyncFunctionDef))
    c = enclosing(node, parent, (ast.ClassDef,))
    return ((c.name + ".") if c else "") + (f.name if f else "<module>")


def report_kind(stmts):
    """How a fallback branch is surfaced: raise > logged/warned > reported_in_response > silent."""
    kinds = set()
    for s in stmts:
        for n in ast.walk(s):
            if isinstance(n, ast.Raise):
                kinds.add("raises")
            if isinstance(n, ast.Call):
                f = n.func
                t = src(f, None)
                if re.search(r"(^|\.)(logger|logging|log|_log|LOGGER|_logger)\.(warning|warn|error|exception|critical)", t):
                    kinds.add("logged_warning")
                elif re.search(r"(^|\.)(logger|logging|log|_log|LOGGER|_logger)\.(info|debug)", t):
                    kinds.add("logged_info_debug")
                elif re.search(r"warnings\.warn$", t):
                    kinds.add("warnings_warn")
                elif t == "print":
                    kinds.add("printed")
                elif isinstance(f, ast.Attribute) and f.attr in ("append", "extend", "add") and \
                        re.search(r"warn|message|note|issue|error|diagnos|flag", src(f.value, None), re.I):
                    kinds.add("reported_in_response")
                elif re.search(r"HTTPException", t):
                    kinds.add("raises")
    if "raises" in kinds:
        return "raises"
    for k in ("logged_warning", "warnings_warn", "reported_in_response", "logged_info_debug", "printed"):
        if k in kinds:
            return k
    return "silent"


def relevance(names_text, rel_path):
    """strong: instrument-specific token; weak: generic dimension word on a geometry path; none otherwise."""
    toks = re.findall(r"[A-Za-z_][A-Za-z0-9_]*", names_text or "")
    if any(MACHINING.search(t) for t in toks):
        return None
    if any(STRONG.search(t) for t in toks):
        return "strong"
    if any(WEAK.search(t) for t in toks) and GEOM_PATH.search(rel_path):
        return "weak"
    return None


findings = []
parse_errors = []


def add(rel, node, pattern, default, key, context, rel_level, report, extra=None):
    d = {"file": rel, "line": node.lineno, "pattern": pattern, "default": default, "key": key,
         "function": context, "relevance": rel_level, "surfaced": report, "code": None}
    if extra:
        d.update(extra)
    findings.append(d)


def default_repr(n):
    v = lit_value(n)
    if v is not None:
        return v
    if is_str(n):
        return n.value
    if isinstance(n, (ast.List, ast.Tuple)):
        nums = [lit_value(x) for x in ast.walk(n) if is_num(x)]
        return f"<{type(n).__name__.lower()} literal: {len(n.elts)} elts, {len(nums)} numbers>"
    if isinstance(n, ast.Dict):
        return f"<dict literal: {len(n.keys)} keys>"
    return src(n, None)


def placeholder_poly(n):
    """literal polygon: List/Tuple of >=3 2-tuples whose elements are numbers or names; returns (npts, is_rect)."""
    if not isinstance(n, (ast.List, ast.Tuple)) or len(n.elts) < 3:
        return None
    pts = []
    for e in n.elts:
        if not (isinstance(e, ast.Tuple) and len(e.elts) == 2):
            return None
        if not all(is_num(x) or isinstance(x, (ast.Name, ast.Attribute, ast.BinOp, ast.UnaryOp)) for x in e.elts):
            return None
        pts.append(e)
    zeros = sum(1 for e in pts for x in e.elts if lit_value(x) == 0)
    rect = len(pts) in (4, 5) and zeros >= 3
    nlit = sum(1 for e in pts for x in e.elts if is_num(x))
    return len(pts), rect, nlit


def scan(root: Path = API_ROOT) -> list:
    """Run the census scanner over <root>/app and return its de-duplicated findings."""
    root = str(root)
    app_dir = os.path.join(root, "app")
    findings.clear()
    parse_errors.clear()
    for dirpath, dirnames, filenames in os.walk(app_dir):
        dirnames[:] = [d for d in dirnames if d not in ("__pycache__", "tests", "test")]
        for fn in filenames:
            if not fn.endswith(".py"):
                continue
            full = os.path.join(dirpath, fn)
            rel = os.path.relpath(full, root).replace("\\", "/")
            if NON_GEOM_PATH.search(rel):
                continue
            try:
                text = open(full, encoding="utf-8").read()
                tree = ast.parse(text)
            except Exception as e:
                parse_errors.append(f"{rel}: {type(e).__name__}")
                continue
            lines = text.splitlines()
            P = Parents()
            P.visit(tree)
            par = P.parent

            for node in ast.walk(tree):
                # ---------------- P1: X.get(key, <literal>) ----------------
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get" \
                        and len(node.args) == 2:
                    keyn, dn = node.args
                    key = keyn.value if is_str(keyn) else src(keyn, None)
                    recv = src(node.func.value, None)
                    # also consider the variable the result is bound to
                    p = par.get(node)
                    bound = ""
                    if isinstance(p, ast.Assign):
                        bound = " ".join(filter(None, (name_of_target(t) for t in p.targets)))
                    elif isinstance(p, (ast.AnnAssign, ast.AugAssign)):
                        bound = name_of_target(p.target) or ""
                    elif isinstance(p, ast.keyword):
                        bound = p.arg or ""
                    if is_num(dn):
                        rl = relevance(f"{key} {bound}", rel) or (relevance(recv, rel) if lit_value(dn) not in (0, 1) else None)
                        if rl:
                            add(rel, node, "P1_get_default", lit_value(dn), key, fn_name(node, par), rl,
                                "silent (inline default)", {"receiver": recv, "bound_to": bound})
                    elif is_str(dn) and isinstance(key, str) and ID_KEY.match(key.split(".")[-1]) and dn.value:
                        add(rel, node, "P1_get_default_id", dn.value, key, fn_name(node, par), "id",
                            "silent (inline default)", {"receiver": recv, "bound_to": bound})
                    elif isinstance(dn, (ast.List, ast.Tuple, ast.Dict)) and has_num_literal(dn):
                        rl = relevance(f"{key} {bound} {recv}", rel)
                        if rl:
                            add(rel, node, "P1_get_default", default_repr(dn), key, fn_name(node, par), rl,
                                "silent (inline default)", {"receiver": recv, "bound_to": bound})
                    # P1_id_lookup_default: table.get(<id variable>, <default>) -- an unknown id silently gets the default
                    if not is_str(keyn) and not (isinstance(dn, ast.Constant) and dn.value is None) \
                            and GEOM_PATH.search(rel) and \
                            (ID_VAR.search(src(keyn, None)) or TABLE.search(recv.split(".")[-1])) \
                            and not MACHINING.search(f"{src(keyn, None)} {recv}"):
                        add(rel, node, "P1_id_lookup_default", default_repr(dn), src(keyn, None), fn_name(node, par),
                            "id_lookup", "silent (inline default)", {"receiver": recv, "bound_to": bound})

                # ---------------- P2: except handler that assigns / returns a literal ----------------
                if isinstance(node, ast.ExceptHandler):
                    tnames = set()
                    if node.type is None:
                        tnames.add("<bare>")
                    else:
                        for t in (node.type.elts if isinstance(node.type, ast.Tuple) else [node.type]):
                            tnames.add(t.attr if isinstance(t, ast.Attribute) else getattr(t, "id", "?"))
                    if not (tnames & (EXC_NAMES | {"<bare>"})):
                        continue
                    rep = report_kind(node.body)
                    if rep == "raises":
                        continue
                    for s in node.body:
                        for n in ast.walk(s):
                            # an id / type variable reassigned to a default member (sh_type = SoundholeType.ROUND)
                            if isinstance(n, ast.Assign) and isinstance(n.value, (ast.Attribute, ast.Name, ast.Call)) \
                                    and GEOM_PATH.search(rel):
                                tn = " ".join(filter(None, (name_of_target(t) for t in n.targets)))
                                if tn and ID_VAR.search(tn) and not MACHINING.search(tn):
                                    add(rel, n, "P2_except_default_id", src(n.value, None), tn, fn_name(n, par), "id",
                                        rep, {"catches": sorted(tnames)})
                            tgt, val = None, None
                            if isinstance(n, ast.Assign) and (is_num(n.value) or is_str(n.value) or
                                                              isinstance(n.value, (ast.List, ast.Tuple, ast.Dict))):
                                tgt, val = " ".join(filter(None, (name_of_target(t) for t in n.targets))), n.value
                            elif isinstance(n, ast.AnnAssign) and n.value is not None and \
                                    (is_num(n.value) or isinstance(n.value, (ast.List, ast.Tuple, ast.Dict))):
                                tgt, val = name_of_target(n.target), n.value
                            elif isinstance(n, ast.Return) and n.value is not None and \
                                    (is_num(n.value) or isinstance(n.value, (ast.List, ast.Tuple, ast.Dict))) and \
                                    has_num_literal(n.value):
                                tgt, val = "return", n.value
                            if val is None:
                                continue
                            if is_str(val):
                                if tgt and ID_KEY.match(tgt.split(" ")[-1]):
                                    add(rel, n, "P2_except_default_id", val.value, tgt, fn_name(n, par), "id", rep,
                                        {"catches": sorted(tnames)})
                                continue
                            if isinstance(val, ast.Dict):
                                keys = " ".join(k.value for k in val.keys if is_str(k))
                                names = f"{tgt} {keys}"
                            else:
                                names = tgt or ""
                            rl = relevance(names, rel)
                            if rl is None and tgt == "return":
                                rl = relevance(fn_name(n, par), rel)
                            if rl and (has_num_literal(val)):
                                add(rel, n, "P2_except_default", default_repr(val), tgt, fn_name(n, par), rl, rep,
                                    {"catches": sorted(tnames)})

                # ---------------- P3: <expr> or <numeric literal> ----------------
                if isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or) and is_num(node.values[-1]):
                    left = " ".join(src(v, None) for v in node.values[:-1])
                    p = par.get(node)
                    bound = ""
                    if isinstance(p, ast.Assign):
                        bound = " ".join(filter(None, (name_of_target(t) for t in p.targets)))
                    elif isinstance(p, ast.keyword):
                        bound = p.arg or ""
                    elif isinstance(p, ast.AnnAssign):
                        bound = name_of_target(p.target) or ""
                    rl = relevance(f"{left} {bound}", rel)
                    if rl:
                        add(rel, node, "P3_or_default", lit_value(node.values[-1]), left[:80], fn_name(node, par), rl,
                            "silent (inline default)", {"bound_to": bound})

                # ---------------- P4: dimension name bound to numeric literal ----------------
                if isinstance(node, (ast.Assign, ast.AnnAssign)):
                    val = node.value
                    if val is None:
                        continue
                    fieldcall = None
                    if isinstance(val, ast.Call) and src(val.func, None).split(".")[-1] in ("Field", "field"):
                        for kw in val.keywords:
                            if kw.arg == "default" and is_num(kw.value):
                                fieldcall = lit_value(kw.value)
                        if val.args and is_num(val.args[0]):
                            fieldcall = lit_value(val.args[0])
                    v = lit_value(val) if fieldcall is None else fieldcall
                    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                    tn = " ".join(filter(None, (name_of_target(t) for t in targets)))
                    if v is None:
                        # id-string defaults on class fields (request models): body_style: str = "dreadnought"
                        sv = None
                        if is_str(val):
                            sv = val.value
                        elif isinstance(val, ast.Call) and src(val.func, None).split(".")[-1] == "Field":
                            for kw in val.keywords:
                                if kw.arg == "default" and is_str(kw.value):
                                    sv = kw.value.value
                            if val.args and is_str(val.args[0]):
                                sv = val.args[0].value
                        if sv and ID_KEY.match(tn or "-") and isinstance(par.get(node), ast.ClassDef):
                            add(rel, node, "P4c_class_field_default_id", sv, tn, fn_name(node, par), "id",
                                "silent (schema default)")
                        continue
                    rl = relevance(tn, rel)
                    if not rl:
                        continue
                    scope = par.get(node)
                    if isinstance(scope, ast.ClassDef):
                        pat = "P4c_class_field_default"
                    elif isinstance(scope, ast.Module):
                        pat = "P4d_module_constant"
                    else:
                        f = enclosing(node, par, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                        pat = "P4a_function_body_literal" if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                            else ("P4c_class_field_default" if isinstance(f, ast.ClassDef) else "P4d_module_constant")
                    add(rel, node, pat, v, tn, fn_name(node, par), rl, "silent (hard-coded)")

                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    a = node.args
                    pos = a.posonlyargs + a.args
                    defs = [None] * (len(pos) - len(a.defaults)) + list(a.defaults)
                    pairs = list(zip(pos, defs)) + list(zip(a.kwonlyargs, a.kw_defaults))
                    for arg, d in pairs:
                        if d is None:
                            continue
                        v = lit_value(d)
                        if v is None and isinstance(d, ast.Call) and src(d.func, None).split(".")[-1] in ("Query", "Body", "Field"):
                            if d.args and is_num(d.args[0]):
                                v = lit_value(d.args[0])
                            for kw in d.keywords:
                                if kw.arg == "default" and is_num(kw.value):
                                    v = lit_value(kw.value)
                        if v is not None:
                            rl = relevance(arg.arg, rel)
                            if rl:
                                add(rel, d, "P4b_param_default", v, arg.arg,
                                    ((enclosing(node, par, (ast.ClassDef,)).name + ".") if enclosing(node, par, (ast.ClassDef,)) else "") + node.name,
                                    rl, "silent (param default)")
                        elif is_str(d) and ID_KEY.match(arg.arg):
                            add(rel, d, "P4b_param_default_id", d.value, arg.arg, node.name, "id", "silent (param default)")

                # ---------------- P5: literal placeholder polygon ----------------
                if isinstance(node, (ast.List, ast.Tuple)):
                    pp = placeholder_poly(node)
                    if pp and not isinstance(par.get(node), (ast.List, ast.Tuple)):
                        npts, rect, nlit = pp
                        if rect or nlit >= 6:
                            p = par.get(node)
                            tn = ""
                            if isinstance(p, ast.Assign):
                                tn = " ".join(filter(None, (name_of_target(t) for t in p.targets)))
                            elif isinstance(p, ast.Dict):
                                try:
                                    i = p.values.index(node)
                                    tn = p.keys[i].value if is_str(p.keys[i]) else ""
                                except ValueError:
                                    pass
                            rl = relevance(tn + " outline", rel) if GEOM_PATH.search(rel) else None
                            if rl and not MACHINING.search(tn):
                                add(rel, node, "P5_placeholder_shape",
                                    f"<{npts}-point {'rectangle' if rect else 'polygon'} literal, {nlit} numeric coords>",
                                    tn, fn_name(node, par), rl, "silent (hard-coded)", {"rectangle": rect})

                # ---------------- P6: final else of a membership if/elif chain assigning a literal ----------------
                if isinstance(node, ast.If) and node.orelse and not (len(node.orelse) == 1 and isinstance(node.orelse[0], ast.If)):
                    # walk up to the head of the chain
                    head = node
                    while isinstance(par.get(head), ast.If) and par[head].orelse == [head]:
                        head = par[head]
                    tests, cur = [], head
                    while True:
                        tests.append(cur.test)
                        if len(cur.orelse) == 1 and isinstance(cur.orelse[0], ast.If):
                            cur = cur.orelse[0]
                        else:
                            break
                    memb = any(isinstance(t, ast.Compare) and any(isinstance(o, (ast.In, ast.Eq)) for o in t.ops)
                               for tt in tests for t in ast.walk(tt))
                    # id-membership: `<id var> in <table>` anywhere in the chain (if style_key in STANDARD_DIAMETERS_MM)
                    id_memb = any(isinstance(t, ast.Compare) and any(isinstance(o, ast.In) for o in t.ops)
                                  and (ID_VAR.search(src(t.left, None)) or
                                       any(TABLE.search(src(c, None).split(".")[-1]) for c in t.comparators))
                                  for tt in tests for t in ast.walk(tt))
                    if memb and cur is node and (len(tests) >= 2 or id_memb):
                        rep6 = report_kind(node.orelse)
                        for s in node.orelse:
                            if not isinstance(s, ast.Assign):
                                continue
                            tn = " ".join(filter(None, (name_of_target(t) for t in s.targets)))
                            if placeholder_poly(s.value) or is_num(s.value) or \
                                    (isinstance(s.value, ast.Dict) and has_num_literal(s.value)):
                                rl = relevance(tn + (" outline" if placeholder_poly(s.value) else ""), rel)
                                if rl:
                                    add(rel, s, "P6_fallback_else", default_repr(s.value), tn, fn_name(s, par), rl, rep6)
                                elif id_memb and GEOM_PATH.search(rel) and not MACHINING.search(tn):
                                    add(rel, s, "P6_fallback_else", default_repr(s.value), tn, fn_name(s, par),
                                        "id_lookup", rep6)
                            elif id_memb and GEOM_PATH.search(rel) and \
                                    isinstance(s.value, (ast.Call, ast.Name, ast.Attribute, ast.Subscript)) and \
                                    not MACHINING.search(tn):
                                # default object / default-table entry (dims = NeckDimensions())
                                add(rel, s, "P6_fallback_else", src(s.value, None)[:80], tn, fn_name(s, par),
                                    "id_lookup", rep6)

                # ---------------- P8: `T[k] if k in T else <default>` ----------------
                if isinstance(node, ast.IfExp) and isinstance(node.test, ast.Compare) and \
                        any(isinstance(o, ast.In) for o in node.test.ops) and GEOM_PATH.search(rel):
                    t = node.test
                    if (ID_VAR.search(src(t.left, None)) or any(TABLE.search(src(c, None).split(".")[-1]) for c in t.comparators)) \
                            and not (isinstance(node.orelse, ast.Constant) and node.orelse.value is None) \
                            and not MACHINING.search(src(t, None)):
                        add(rel, node, "P8_ifexp_default", default_repr(node.orelse), src(t, None)[:80], fn_name(node, par),
                            "id_lookup", "silent (inline default)")

                # ---------------- P7: spec lookup +/- literal offset ----------------
                if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub)):
                    for a_, b_ in ((node.left, node.right), (node.right, node.left)):
                        v = lit_value(b_)
                        if v is not None and abs(v) >= 5 and any(
                                (isinstance(x, ast.Call) and isinstance(x.func, ast.Attribute) and x.func.attr == "get")
                                for x in ast.walk(a_)):
                            t = src(a_, None)
                            rl = relevance(t, rel)
                            if rl:
                                add(rel, node, "P7_spec_offset", v, t[:100], fn_name(node, par), rl, "silent (hard-coded)")
                            break

    # dedupe (same file:line:pattern)
    seen, uniq = set(), []
    for f in findings:
        k = (f["file"], f["line"], f["pattern"], str(f["default"]))
        if k not in seen:
            seen.add(k)
            uniq.append(f)
    findings[:] = uniq

    return list(findings)


# ============================================================================================
# Ratchet
# ============================================================================================


def id_substitution_sites(root: Path = API_ROOT) -> collections.Counter:
    """Counter of id-substitution sites on instrument-geometry paths, keyed without line numbers."""
    sites = collections.Counter()
    for f in scan(root):
        if f["relevance"] not in ID_RELEVANCE or not GEOM_PATH.search(f["file"]):
            continue
        sites[f"{f['file']}::{f['function']}::{f['pattern']}::{f['key']}::{f['default']}"] += 1
    return sites


def load_baseline(path: Path = BASELINE_PATH) -> collections.Counter:
    data = json.loads(path.read_text(encoding="utf-8"))
    return collections.Counter(data["sites"])


def write_baseline(sites: collections.Counter, path: Path = BASELINE_PATH) -> None:
    data = {
        "schema": "fail_open_id_substitution_baseline_v1",
        "order": "ORDER-P1-R4A (INV-037 Phase 1, scope item 9)",
        "scanner": "INV-037 stage2 cfo_static.py (vendored), relevance id/id_lookup, instrument-geometry paths",
        "site_count": sum(sites.values()),
        "sites": dict(sorted(sites.items())),
    }
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(data, indent=1) + "\n")


def compare(current: collections.Counter, baseline: collections.Counter):
    new = {k: current[k] - baseline.get(k, 0) for k in current if current[k] > baseline.get(k, 0)}
    resolved = {k: baseline[k] - current.get(k, 0) for k in baseline if baseline[k] > current.get(k, 0)}
    return new, resolved


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("--write-baseline", action="store_true", help="regenerate the full baseline from HEAD")
    args = ap.parse_args(argv)

    current = id_substitution_sites()
    if args.write_baseline:
        write_baseline(current)
        print(f"check_fail_open_id_substitution: baseline written ({sum(current.values())} sites)")
        return 0

    new, resolved = compare(current, load_baseline())
    if resolved:
        print(f"check_fail_open_id_substitution: {sum(resolved.values())} baselined site(s) resolved "
              f"(run --write-baseline to lock in)")
    if new:
        print("check_fail_open_id_substitution: FAIL - new id-substitution site(s):", file=sys.stderr)
        for k, n in sorted(new.items()):
            print(f"  +{n} {k}", file=sys.stderr)
        print("An unknown instrument/model/style/variant/preset id must be an error, not a default "
              "(ORDER-P1-R4A).", file=sys.stderr)
        return 1
    print(f"check_fail_open_id_substitution: PASS ({sum(current.values())} baselined sites, 0 new)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
