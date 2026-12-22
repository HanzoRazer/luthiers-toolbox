#!/usr/bin/env python3
"""WO-PROVENANCE-1 number provenance census (read-only).

Lists every number in a census slice that stands for a physical, process,
material, acoustic, machine or cost value, says where it came from, and
traces who reads it. Nothing in the repository is changed.

Usage (from the repository root):

    python scripts/audits/number_provenance_census.py --slice T1-S1 \\
        --baseline aac4718fd --out docs/audits/number_provenance

The scanned paths must be identical to the baseline commit (checked with
``git diff --quiet <baseline> -- <paths>``), so line numbers in the CSV are
line numbers at that commit.

Rules (owner answers to WO-PROVENANCE-1 Q1-Q9):

* provenance: SOURCED only when the value was checked against its source in
  this WO (done by hand, recorded in CHECKED); a source named in the file is
  SOURCED_CLAIMED, at the scope where it is named (line, comment block,
  function/class docstring, module docstring, JSON object note, JSON _meta);
  an arithmetic expression made only of literals is one DERIVED row; a value
  the file calls a placeholder/stub/TODO/example is PLACEHOLDER; anything
  else is UNKNOWN. A round value is not evidence either way.
* marker words (default, typical, estimated, rough, approximate, nominal, ...)
  are leads only: they go in the ``markers`` column and change nothing.
* 0 and 1 are excluded only in index, loop and boolean positions. The number
  in ``<expr> or <number>`` is not a boolean position: it is a fallback value
  and a row, flagged (``or`` also replaces a legitimate 0). Only an epsilon
  (0 < abs value < 1e-6, e.g. ``or 1e-9``) stays excluded, as a zero-division
  guard. Exact unit
  factors (25.4, 60 with time names, 1000 with metre/second names, full pi)
  are excluded and counted; 25/25.0 next to inch arithmetic and short pi
  (3.14, 3.1416) are rows, flagged.
* every excluded literal is written to the EXCLUDED sidecar with its reason,
  so nothing leaves the census silently.
* readers are a static trace. When none is found the row says
  ``untraced: <reason>``.
"""
from __future__ import annotations

import argparse
import ast
import csv
import io
import json
import math
import re
import subprocess
import sys
import tokenize
from collections import defaultdict
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any, Iterable, Iterator

# --------------------------------------------------------------------------
# Slices
# --------------------------------------------------------------------------

SLICES: dict[str, dict[str, Any]] = {
    "T1-S1": {
        "title": "machine profiles, feeds/speeds, post-processors, tool libraries",
        "tier": "T1",
        "tier_basis": "WO-T1-LIST",  # defined in docs/audits/number_provenance/README.md
        # Membership is by subject, wherever the file lives. Values defined in
        # these files belong to this slice; readers in other slices are listed.
        "members": [
            "services/api/app/assets/machine_profiles.json",
            "services/api/app/assets/post_profiles.json",
            "services/api/app/data/machines.json",
            "services/api/app/data/posts.json",
            "services/api/app/data/posts/*.json",
            "services/api/app/data/tool_library.json",
            "services/api/app/data/tool_library.py",
            "services/api/app/data/validate_tool_library.py",
            "services/api/app/data_registry/edition/pro/machines/*.json",
            "services/api/app/data_registry/edition/pro/posts/*.json",
            "services/api/app/data_registry/edition/pro/tools/*.json",
            "services/api/app/data_registry/system/tools/*.json",
            "services/api/app/cam_core/feeds_speeds/**/*.py",
            "services/api/app/cam_core/feeds_speeds/**/*.json",
            "services/api/app/cam_core/tools/**/*.py",
            "services/api/app/cam/machines.py",
            "services/api/app/cam/machine_limits.py",
            "services/api/app/cam/feed_caps.py",
            "services/api/app/cam/feedtime.py",
            "services/api/app/cam/feedtime_l3.py",
            "services/api/app/cam/post_processor.py",
            "services/api/app/cam/post_profiles.py",
            "services/api/app/cam/rosette/cnc/cnc_machine_profiles.py",
            "services/api/app/rmos/posts/*.py",
            "services/api/app/utils/post_presets.py",
            "services/api/app/util/post_injection_helpers.py",
            "services/api/app/post_injection_dropin.py",
            "services/api/app/saw_lab/machine_profile_resolver.py",
            "services/api/app/api_v1/machines.py",
            "services/api/app/routers/machines_consolidated_router.py",
            "services/api/app/routers/posts_consolidated_router.py",
            "services/api/app/routers/cam_post_v155_router.py",
            "services/api/app/routers/tooling/*.py",
        ],
    },
}

#: Where readers are looked for. Tests are not readers.
READER_ROOTS = ["services/api", "services/blueprint-import", "services/photo-vectorizer", "scripts"]
READER_SKIP = re.compile(r"(^|/)(tests?|__pycache__|node_modules|\.venv|venv)(/|$)|^scripts/audits/")

#: Values checked by hand against their source in this WO: (file, line) -> evidence.
CHECKED: dict[tuple[str, int], str] = {}

# --------------------------------------------------------------------------
# Text rules
# --------------------------------------------------------------------------

SOURCE_RE = re.compile(
    r"(?i:\bsource[sd]?\s*[:=]|\bsourced\s+from\b|\bref(?:erence)?\s*:|\bdatasheet\b|\bdata\s+sheet\b"
    r"|\bspec(?:ification)?\s+sheet\b|\bmanufacturer(?:'s)?\s+(?:spec|data|rating|recommend\w*)"
    r"|\bhandbook\b|https?://\S+|\bGTR-?\d+|\bper\s+(?:the\s+)?(?:manual|datasheet|spec))"
    r"|\bper\s+(?:the\s+)?[A-Z][\w\-]{2,}"
)
PLACEHOLDER_RE = re.compile(
    r"(?i)\b(placeholder|stub|todo|fixme|tbd|dummy|update with your|example (?:value|data|only)|sample (?:value|data))\b"
)
MARKER_RE = re.compile(
    r"(?i)\b(default|typical(?:ly)?|placeholder|estimated?|rough(?:ly)?|approx(?:imate(?:ly)?)?|nominal|stub"
    r"|conservative|assumed?|guess(?:ed)?)\b"
)
MEASURED_RE = re.compile(r"(?i)\bmeasured\b")

#: Pure software names (ports, timeouts, retries, page/cache sizes, UI pixels). Applied only to a plain
#: identifier, never to a derived label such as "return of f" or "compare x". Physical words used in
#: machining (offset, limit, thread, buffer) are deliberately absent.
SOFTWARE_NAME_RE = re.compile(
    r"(?i)^(?:.*_)?(timeout\w*|retry|retries|backoff\w*|port|page_size|per_page|page|cache\w*|ttl\w*|max_items"
    r"|max_results|version|schema_version|status_code|http\w*|indent|width_px|height_px|\w*_px|px|font\w*"
    r"|pixels?|dpi|log_?level|logging_level|max_len|maxlen|max_length|min_length|random_seed|seed|workers?"
    r"|max_workers|num_threads|pool_size|batch_size|chunk_size|queue_size|history_size|max_entries|max_age|max_\w*files|max_\w*_count_files"
    r"|expires?|poll_interval\w*|debounce\w*|z_index|opacity|line_?width|stroke_width)$"
)
INTERNAL_REF_RE = re.compile(r"(?i)docs/|\.md\b|\bADR-?\d|governance|LANE:|sprint|handoff")
#: Names whose 0/1 is a software index or count, not a value.
INDEX_NAME_RE = re.compile(r"^(i|j|k|n|idx|index|count|cnt|num|len|length|pos|start|end|step|attempt|line_no|lineno)$")

UNIT_SUFFIXES = [
    ("_mm_per_min", "mm/min"), ("_mm_min", "mm/min"), ("_mm_s", "mm/s"), ("_ipm", "in/min"), ("_in_min", "in/min"),
    ("_kg_m3", "kg/m^3"), ("_g_cm3", "g/cm^3"), ("_mm_s2", "mm/s^2"), ("_mm_per_s2", "mm/s^2"), ("_mm_per_tooth", "mm/tooth"), ("chipload_mm", "mm/tooth"), ("_mm", "mm"), ("_in", "in"), ("_inch", "in"),
    ("_m", "m"), ("_um", "um"), ("_rpm", "rpm"), ("rpm", "rpm"), ("_deg", "deg"), ("_degrees", "deg"),
    ("_rad", "rad"), ("_pct", "%"), ("_percent", "%"), ("_ms", "ms"), ("_sec", "s"), ("_seconds", "s"),
    ("_s", "s"), ("_hours", "h"), ("_hr", "h"), ("_kw", "kW"), ("_w", "W"), ("_hz", "Hz"),
    ("_kg", "kg"), ("_nm", "N*m"), ("_usd", "USD"),
]
#: "_min" is minutes only next to a time word; MIN_FEED / SESSION_FACTOR_MIN mean minimum.
TIME_MIN_RE = re.compile(r"(?i)(time|duration|cycle|dwell|runtime|elapsed|per)_min$")

GCODE_HINT = re.compile(r"\b(?:G0?[0-4]|G1[78]|G2[01]|G5[3-9]|G8[0-9]|G9[0-4]|M0?[0-9]|M30)\b")
GCODE_WORD = re.compile(r"(?<![A-Za-z{])([XYZFSPRIJKQ])(-?\d+(?:\.\d+)?)(?![\w}])")


def unit_for(name: str) -> str:
    n = name.lower()
    if TIME_MIN_RE.search(n):
        return "min"
    for suf, unit in UNIT_SUFFIXES:
        if n.endswith(suf):
            return unit
    if "feed" in n or "rapid" in n or "plunge" in n:
        return "(feed; unit not stated)"
    return ""


def clip(s: str, n: int = 160) -> str:
    s = " ".join(s.split())
    return s if len(s) <= n else s[: n - 3] + "..."


# --------------------------------------------------------------------------
# Row
# --------------------------------------------------------------------------


@dataclass
class Row:
    slice: str
    tier: str
    tier_basis: str
    file: str
    line: int
    symbol: str
    subject: str
    quantity: str
    value: str
    unit: str
    provenance: str
    evidence: str
    markers: str = ""
    readers: str = ""
    reader_kinds: str = ""
    untraced: str = ""
    conflicts: str = ""
    flags: str = ""
    ledger: str = ""
    # not written
    kind: str = field(default="", repr=False)
    module: str = field(default="", repr=False)
    owner: str = field(default="", repr=False)  # qualname of enclosing function / class / dict var
    key: str = field(default="", repr=False)


CSV_FIELDS = [f.name for f in fields(Row) if f.name not in ("kind", "module", "owner", "key")]


@dataclass
class Excluded:
    file: str
    line: int
    value: str
    reason: str
    context: str


# --------------------------------------------------------------------------
# Provenance from text at several scopes
# --------------------------------------------------------------------------


def classify_text(scoped: list[tuple[str, str]]) -> tuple[str, str, str]:
    """scoped = [(scope, text), ...] innermost first. Returns (provenance, evidence, markers)."""
    markers: list[str] = []
    for scope, text in scoped:
        for m in MARKER_RE.finditer(text):
            markers.append(f"{m.group(1).lower()}@{scope}")
    for scope, text in scoped:
        ph = PLACEHOLDER_RE.search(text)
        src = next((m for m in SOURCE_RE.finditer(text) if not INTERNAL_REF_RE.search(text[m.start(): m.end() + 70])), None)
        if ph:
            return "PLACEHOLDER", f'{scope}: "{excerpt(text, ph)}"', ";".join(dict.fromkeys(markers))
        if src:
            ev = f'{scope}: "{excerpt(text, src)}"'
            if MEASURED_RE.search(text):
                ev += " (states measured; measurement record not checked)"
            return "SOURCED_CLAIMED", ev, ";".join(dict.fromkeys(markers))
    return "UNKNOWN", "", ";".join(dict.fromkeys(markers))


def excerpt(text: str, m: re.Match[str], width: int = 70) -> str:
    """The matched words with some context, as quoted evidence."""
    flat = " ".join(text.split())
    i = flat.find(" ".join(m.group(0).split()))
    if i < 0:
        return clip(flat)
    lo, hi = max(0, i - width), min(len(flat), i + len(m.group(0)) + width)
    return ("..." if lo else "") + flat[lo:hi] + ("..." if hi < len(flat) else "")


# --------------------------------------------------------------------------
# Python extraction
# --------------------------------------------------------------------------


def is_num(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and type(node.value) in (int, float)


def num_value(node: ast.AST) -> float | int | None:
    if is_num(node):
        return node.value  # type: ignore[attr-defined]
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)) and is_num(node.operand):
        v = node.operand.value  # type: ignore[attr-defined]
        return -v if isinstance(node.op, ast.USub) else v
    return None


def literal_only(node: ast.AST) -> bool:
    if num_value(node) is not None:
        return True
    if isinstance(node, ast.BinOp):
        return literal_only(node.left) and literal_only(node.right)
    return False


def eval_literal(node: ast.AST) -> float:
    return eval(compile(ast.Expression(node), "<expr>", "eval"), {"__builtins__": {}})  # noqa: S307 literal-only


def fmt(v: Any) -> str:
    if isinstance(v, float):
        return repr(round(v, 6))
    return str(v)


class PyFile:
    def __init__(self, rel: str, text: str):
        self.rel = rel
        self.text = text
        self.lines = text.splitlines()
        self.tree = ast.parse(text)
        self.parent: dict[ast.AST, ast.AST] = {}
        for node in ast.walk(self.tree):
            for ch in ast.iter_child_nodes(node):
                self.parent[ch] = node
        self.comments: dict[int, str] = {}
        try:
            for tok in tokenize.generate_tokens(io.StringIO(text).readline):
                if tok.type == tokenize.COMMENT:
                    self.comments[tok.start[0]] = tok.string.lstrip("#").strip()
        except (tokenize.TokenError, IndentationError):
            pass

    def seg(self, node: ast.AST) -> str:
        return ast.get_source_segment(self.text, node) or ""

    def ancestors(self, node: ast.AST) -> Iterator[ast.AST]:
        while node in self.parent:
            node = self.parent[node]
            yield node

    def stmt_of(self, node: ast.AST) -> ast.stmt:
        cur = node
        while not isinstance(cur, ast.stmt):
            cur = self.parent[cur]
        return cur

    def scope_chain(self, node: ast.AST) -> list[ast.AST]:
        return [a for a in self.ancestors(node) if isinstance(a, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]

    def qualname(self, node: ast.AST) -> str:
        names = [a.name for a in reversed(self.scope_chain(node))]  # type: ignore[attr-defined]
        return ".".join(names) or "<module>"

    def block_comment_above(self, line: int) -> str:
        out: list[str] = []
        ln = line - 1
        while ln >= 1 and ln in self.comments and self.lines[ln - 1].strip().startswith("#"):
            out.append(self.comments[ln])
            ln -= 1
        return " ".join(reversed(out))

    def text_scopes(self, node: ast.AST) -> list[tuple[str, str]]:
        stmt = self.stmt_of(node)
        scoped: list[tuple[str, str]] = []
        line = getattr(node, "lineno", stmt.lineno)
        end = getattr(stmt, "end_lineno", line) or line
        same = " ".join(self.comments[ln] for ln in range(line, end + 1) if ln in self.comments)
        if same:
            scoped.append(("line comment", same))
        above = self.block_comment_above(stmt.lineno)
        if above:
            scoped.append(("comment block", above))
        for a in self.scope_chain(node):
            doc = ast.get_docstring(a)  # type: ignore[arg-type]
            if doc:
                scoped.append((f"docstring {a.name}", doc))  # type: ignore[attr-defined]
        mdoc = ast.get_docstring(self.tree)
        if mdoc:
            scoped.append(("module docstring", mdoc))
        return scoped


GUARD_CALLS = {"range", "enumerate", "islice", "sleep", "HTTPException", "zip", "len"}
LOG_CALLS = {"debug", "info", "warning", "error", "exception", "critical", "print", "log"}


def call_name(call: ast.Call) -> str:
    f = call.func
    if isinstance(f, ast.Name):
        return f.id
    if isinstance(f, ast.Attribute):
        return f.attr
    return ""


def target_name(t: ast.AST) -> str:
    if isinstance(t, ast.Name):
        return t.id
    if isinstance(t, ast.Attribute):
        return t.attr
    if isinstance(t, ast.Subscript) and isinstance(t.slice, ast.Constant):
        return str(t.slice.value)
    return ""


class PyExtractor:
    def __init__(self, pf: PyFile, module: str, slice_id: str, cfg: dict[str, Any]):
        self.pf = pf
        self.module = module
        self.slice_id = slice_id
        self.cfg = cfg
        self.rows: list[Row] = []
        self.excluded: list[Excluded] = []
        self.done: set[int] = set()

    # ---- exclusions -------------------------------------------------------
    def or_fallback(self, outer: ast.AST) -> bool:
        """True for the number in ``<expr> or <number>``: the value used when the left side is falsy."""
        p = self.pf.parent.get(outer)
        return isinstance(p, ast.BoolOp) and isinstance(p.op, ast.Or) and p.values[0] is not outer

    def exclusion(self, outer: ast.AST, v: float | int, ctx_name: str) -> str:
        pf = self.pf
        p = pf.parent.get(outer)
        if isinstance(p, ast.Subscript) and p.slice is outer:
            return "index"
        if isinstance(p, ast.Slice) or isinstance(p, ast.Index if hasattr(ast, "Index") else ()):  # type: ignore[arg-type]
            return "index"
        if isinstance(p, ast.keyword) and p.arg in ("gt", "ge") and v in (0, 1, 0.0, 1.0):
            return f"sign/emptiness guard (validation {p.arg}={v})"
        if isinstance(p, ast.keyword) and p.arg in ("status_code", "indent", "maxsplit", "ndigits_display"):
            return f"software: {p.arg}"
        for a in pf.ancestors(outer):
            if isinstance(a, ast.Call):
                cn = call_name(a)
                if cn in ("split", "rsplit") and outer in a.args[1:]:
                    return "software: maxsplit"
                if cn in ("range", "enumerate", "islice"):
                    return f"loop bound ({cn})"
                if cn in ("sleep",):
                    return "software: sleep"
                if cn == "HTTPException":
                    return "software: http status"
                if cn in LOG_CALLS and isinstance(a.func, ast.Attribute) and "log" in pf.seg(a.func.value).lower():
                    return "software: logging"
                break
            if isinstance(a, ast.stmt):
                break
        if isinstance(p, ast.AugAssign) and v in (1, -1):
            return "counter increment"
        if isinstance(p, ast.Compare) and v in (0, 1, 0.0, 1.0):
            others = [p.left] + list(p.comparators)
            txt = " ".join(pf.seg(o) for o in others if o is not outer)
            if v in (0, 0.0) or re.search(r"\blen\(|count|\bn\b|idx|index", txt):
                return "sign/emptiness guard"
        or_fallback = self.or_fallback(outer)
        if or_fallback and 0 < abs(v) < 1e-6:
            return "zero-division guard"
        if not or_fallback and (
            isinstance(p, (ast.BoolOp, ast.If, ast.While)) or (isinstance(p, ast.UnaryOp) and isinstance(p.op, ast.Not))
        ):
            return "boolean"
        if isinstance(p, ast.BinOp) and v in (1, 1.0, 2) and isinstance(p.op, (ast.Add, ast.Sub, ast.FloorDiv, ast.Mod)):
            other = p.right if p.left is outer else p.left
            if re.search(r"\blen\(|\b(i|j|k|n|idx|index|count)\b", pf.seg(other)):
                return "index arithmetic"
        if v in (0, 1) and INDEX_NAME_RE.match(ctx_name or ""):
            return f"index/count name ({ctx_name})"
        if ctx_name and re.fullmatch(r"[A-Za-z_]\w*", ctx_name) and SOFTWARE_NAME_RE.search(ctx_name):
            return f"software name ({ctx_name})"
        if isinstance(p, ast.BinOp) and isinstance(p.op, (ast.Mult, ast.Div)):
            other = pf.seg(p.right if p.left is outer else p.left).lower()
            if v == 25.4:
                return "exact unit factor 25.4"
            if isinstance(v, float) and abs(v - math.pi) < 1e-12:
                return "exact unit factor pi"
            if v in (60, 60.0) and re.search(r"min|sec|_s\b|second|hour|minute", other):
                return "exact unit factor 60"
            if v in (1000, 1000.0) and re.search(r"_m\b|meter|metre|_ms\b|_s\b|sec|kw|_km|_kg|\bms\b", other):
                return "exact unit factor 1000"
        return ""

    # ---- context ----------------------------------------------------------
    def context(self, outer: ast.AST) -> dict[str, str]:
        """Name the value: quantity (key path, keyword, target) and subject (ids, preset keys)."""
        pf = self.pf
        ctx: dict[str, str] = {"kind": "inline", "subject": "", "symbol": "", "owner": pf.qualname(outer), "key": ""}
        parts: list[str] = []  # quantity parts, innermost first
        dict_key_at: set[int] = set()  # indexes in parts that came from a dict key
        ids: list[tuple[str, int]] = []  # (subject id, len(parts) when found), innermost first
        child = outer

        def id_from(pairs: list[tuple[Any, ast.AST]], skip: ast.AST) -> None:
            for k, v in pairs:
                if k in SUBJECT_KEYS_PY and isinstance(v, ast.Constant) and isinstance(v.value, str) and v is not skip:
                    ids.append((v.value, len(parts)))
                    return

        def finish(name: str = "") -> dict[str, str]:
            if not parts and name:
                parts.append(name)
            if ids:
                outer_n = ids[-1][1]
                q = list(reversed(parts[:outer_n] or parts[:1]))
                ctx["subject"] = ctx["subject"] or " / ".join(i for i, _ in reversed(ids))
            elif len(parts) >= 2 and (len(parts) - 1) in dict_key_at:
                q = list(reversed(parts[:-1]))
                ctx["subject"] = ctx["subject"] or parts[-1]
            elif len(parts) >= 2:
                q = list(reversed(parts))
            else:
                q = parts[:1]
            ctx["quantity"] = ".".join(q)
            return ctx

        for a in pf.ancestors(outer):
            if isinstance(a, ast.keyword):
                call = pf.parent.get(a)
                cn = call_name(call) if isinstance(call, ast.Call) else ""
                if cn in ("Field", "field", "Query", "Body", "Form") and a.arg in ("default", "ge", "le", "gt", "lt"):
                    ctx["key"] = a.arg
                else:
                    parts.append(a.arg or "**")
                    ctx.setdefault("callee", cn)
                    if isinstance(call, ast.Call):
                        id_from([(k.arg, k.value) for k in call.keywords], a.value)
                child = a
                continue
            if isinstance(a, ast.Call):
                if child in a.args:
                    cn = call_name(a)
                    i = a.args.index(child)
                    if cn in ("get", "pop", "setdefault", "getattr", "getenv") and i == len(a.args) - 1 and i >= 1 \
                            and isinstance(a.args[i - 1], ast.Constant) and isinstance(a.args[i - 1].value, str):
                        parts.append(f"{a.args[i - 1].value} (fallback of .{cn})")
                        ctx["fallback"] = "1"
                    elif cn in ("float", "int", "abs", "Decimal", "str") and parts:
                        pass  # a conversion wrapper does not name the quantity
                    else:
                        parts.append(f"{cn}(arg{i})")
                        ctx.setdefault("callee", cn)
                child = a
                continue
            if isinstance(a, ast.Dict):
                for k, v in zip(a.keys, a.values):
                    if v is child and isinstance(k, ast.Constant):
                        dict_key_at.add(len(parts))
                        parts.append(str(k.value))
                        if ctx["kind"] == "inline":
                            ctx["kind"] = "dict_value"
                id_from([(k.value if isinstance(k, ast.Constant) else None, v) for k, v in zip(a.keys, a.values)], child)
                child = a
                continue
            if isinstance(a, (ast.List, ast.Tuple, ast.Set, ast.BinOp, ast.UnaryOp, ast.IfExp)):
                child = a
                continue
            if isinstance(a, ast.arguments):
                fn = pf.parent[a]
                pos = a.posonlyargs + a.args
                if child in a.defaults:
                    arg = pos[len(pos) - len(a.defaults) + a.defaults.index(child)]
                elif child in a.kw_defaults:
                    arg = a.kwonlyargs[a.kw_defaults.index(child)]
                else:
                    return finish()
                owner = (pf.qualname(fn) + "." + fn.name).replace("<module>.", "")  # type: ignore[attr-defined]
                ctx.update(kind="param_default", symbol=f"{owner}({arg.arg})", owner=owner, key=arg.arg)
                parts.clear()
                return finish(arg.arg)
            if isinstance(a, (ast.Assign, ast.AnnAssign)):
                tgt = a.targets[0] if isinstance(a, ast.Assign) else a.target
                name = target_name(tgt)
                scope = pf.scope_chain(a)
                in_class = bool(scope) and isinstance(scope[0], ast.ClassDef)
                in_func = bool(scope) and isinstance(scope[0], (ast.FunctionDef, ast.AsyncFunctionDef))
                if in_class:
                    cls = scope[0].name  # type: ignore[attr-defined]
                    ctx.update(kind="class_attr", owner=cls, key=name, symbol=f"{pf.qualname(a)}.{name}")
                    if not parts:
                        ctx["subject"] = f"{cls} default"
                    return finish(name)
                if not in_func and isinstance(tgt, ast.Name):
                    ctx.update(kind="module_const" if ctx["kind"] == "inline" else ctx["kind"] + "@module_const",
                               owner=name, key=name, symbol=name)
                    if parts and not ids:
                        # a module-level table: the outermost key names the subject
                        return finish()
                    return finish(name)
                ctx["symbol"] = f"{pf.qualname(a)}:{name}"
                return finish(name)
            if isinstance(a, ast.Return):
                ctx["symbol"] = pf.qualname(a)
                return finish(f"return of {pf.qualname(a)}")
            if isinstance(a, ast.Compare):
                if not parts:
                    others = [a.left] + list(a.comparators)
                    parts.append("compare " + clip(" ".join(pf.seg(o) for o in others if o is not child), 60))
                child = a
                continue
            if isinstance(a, ast.stmt):
                ctx["symbol"] = ctx["symbol"] or pf.qualname(a)
                return finish()
            child = a
        return finish()

    # ---- emit -------------------------------------------------------------
    def run(self) -> None:
        for node in ast.walk(self.pf.tree):
            if id(node) in self.done:
                continue
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                self.gcode_words(node)
                continue
            v = num_value(node)
            if v is None or isinstance(node, ast.Constant) and isinstance(self.pf.parent.get(node), ast.UnaryOp):
                continue
            self.handle(node, v)

    def top_binop(self, node: ast.AST) -> ast.AST:
        top = node
        while isinstance(self.pf.parent.get(top), (ast.BinOp, ast.UnaryOp)):
            top = self.pf.parent[top]
        return top

    def handle(self, node: ast.AST, v: float | int) -> None:
        pf = self.pf
        top = self.top_binop(node)
        derived = top is not node and literal_only(top)
        outer = top if derived else node
        if derived:
            for sub in ast.walk(top):
                self.done.add(id(sub))
            v = eval_literal(top)
        ctx = self.context(outer)
        line = getattr(outer, "lineno", 0)
        reason = "" if derived else self.exclusion(node, v, ctx.get("quantity", ""))
        if reason:
            self.excluded.append(Excluded(pf.rel, line, fmt(v), reason, clip(pf.seg(pf.stmt_of(node)), 100)))
            return
        flags: list[str] = []
        par = pf.parent.get(node)
        if isinstance(par, ast.BinOp) and isinstance(par.op, (ast.Mult, ast.Div)):
            if v in (25, 25.0):
                flags.append("approx unit factor? 25 next to * or / (25.4?)")
            if isinstance(v, float) and v != math.pi and abs(v - math.pi) < 0.01:
                flags.append(f"approx pi {v}")
            if v in (1000, 1000.0, 60, 60.0):
                flags.append("possible unit factor (not excluded: names do not show the unit)")
        if v in (0, 1, 0.0, 1.0):
            flags.append("0/1 in a value position")
        scoped = pf.text_scopes(outer)
        prov, ev, markers = classify_text(scoped)
        if derived and prov == "UNKNOWN":
            prov, ev = "DERIVED", f"expression: {clip(pf.seg(top), 120)}"
        elif derived:
            ev = f"{ev}; expression: {clip(pf.seg(top), 120)}"
        if (pf.rel, line) in CHECKED:
            prov, ev = "SOURCED", CHECKED[(pf.rel, line)]
        q = ctx.get("quantity") or "(unnamed)"
        if ctx.get("callee") and ctx["kind"] == "inline":
            ctx["kind"] = "call_arg"
        self.rows.append(Row(
            slice=self.slice_id, tier=self.cfg["tier"], tier_basis=self.cfg["tier_basis"], file=pf.rel, line=line,
            symbol=ctx.get("symbol") or ctx["owner"], subject=ctx.get("subject", ""), quantity=q, value=fmt(v),
            unit=unit_for(q), provenance=prov, evidence=ev, markers=markers, flags="; ".join(flags),
            kind=ctx["kind"], module=self.module, owner=ctx["owner"], key=ctx.get("key", ""),
        ))
        if ctx.get("fallback"):
            self.rows[-1].flags = "; ".join(filter(None, [self.rows[-1].flags, "silent fallback when the key is missing"]))
        if not derived and self.or_fallback(node):
            self.rows[-1].flags = "; ".join(filter(None, [
                self.rows[-1].flags,
                "silent fallback when the left side is falsy (`or` also replaces a legitimate 0)",
            ]))
        if ctx.get("callee"):
            self.rows[-1].flags = "; ".join(filter(None, [self.rows[-1].flags, f"passed to {ctx['callee']}()"]))

    def gcode_words(self, node: ast.Constant) -> None:
        s = node.value
        if not GCODE_HINT.search(s):
            return
        p = self.pf.parent.get(node)
        if isinstance(p, ast.Expr):  # docstring
            return
        for m in GCODE_WORD.finditer(s):
            letter, num = m.group(1), m.group(2)
            ctx = self.context(node)
            prov, ev, markers = classify_text(self.pf.text_scopes(node))
            self.rows.append(Row(
                slice=self.slice_id, tier=self.cfg["tier"], tier_basis=self.cfg["tier_basis"], file=self.pf.rel,
                line=node.lineno, symbol=ctx.get("symbol") or ctx["owner"], subject=ctx.get("subject", ""),
                quantity=f"G-code word {letter} in {clip(repr(s), 50)}", value=num,
                unit=GCODE_UNITS.get(letter, ""), provenance=prov, evidence=ev, markers=markers,
                flags="number inside a G-code string", kind=ctx["kind"] if ctx["kind"] != "inline" else "gcode_string",
                module=self.module, owner=ctx["owner"], key=ctx.get("key", ""),
            ))


GCODE_UNITS = {"X": "mm or in (modal)", "Y": "mm or in (modal)", "Z": "mm or in (modal)", "F": "feed (modal units)",
               "S": "rpm", "P": "s or ms (controller)", "R": "mm or in (modal)", "I": "mm or in", "J": "mm or in",
               "K": "mm or in", "Q": "mm or in"}


# --------------------------------------------------------------------------
# JSON extraction with line numbers
# --------------------------------------------------------------------------


class JsonScanner:
    """Minimal JSON parser that keeps line numbers for every scalar."""

    WS = " \t\r\n"

    def __init__(self, text: str):
        self.t = text
        self.i = 0
        self.line = 1

    def ws(self) -> None:
        t = self.t
        while self.i < len(t) and t[self.i] in self.WS:
            if t[self.i] == "\n":
                self.line += 1
            self.i += 1

    def parse(self) -> Any:
        self.ws()
        v = self.value()
        return v

    def value(self) -> Any:
        self.ws()
        c = self.t[self.i]
        line = self.line
        if c == "{":
            self.i += 1
            out: list[tuple[str, Any]] = []
            self.ws()
            if self.t[self.i] == "}":
                self.i += 1
                return ("obj", line, out)
            while True:
                self.ws()
                k = self.string()
                self.ws()
                assert self.t[self.i] == ":"
                self.i += 1
                out.append((k, self.value()))
                self.ws()
                if self.t[self.i] == ",":
                    self.i += 1
                    continue
                assert self.t[self.i] == "}"
                self.i += 1
                return ("obj", line, out)
        if c == "[":
            self.i += 1
            arr: list[Any] = []
            self.ws()
            if self.t[self.i] == "]":
                self.i += 1
                return ("arr", line, arr)
            while True:
                arr.append(self.value())
                self.ws()
                if self.t[self.i] == ",":
                    self.i += 1
                    continue
                assert self.t[self.i] == "]"
                self.i += 1
                return ("arr", line, arr)
        if c == '"':
            return ("str", line, self.string())
        m = re.compile(r"-?\d+(\.\d+)?([eE][+-]?\d+)?|true|false|null").match(self.t, self.i)
        assert m, f"bad json at line {self.line}"
        self.i = m.end()
        tok = m.group(0)
        if tok in ("true", "false", "null"):
            return ("lit", line, tok)
        return ("num", line, json.loads(tok))

    def string(self) -> str:
        assert self.t[self.i] == '"'
        j = self.i + 1
        while True:
            if self.t[j] == "\\":
                j += 2
                continue
            if self.t[j] == '"':
                break
            j += 1
        s = json.loads(self.t[self.i: j + 1])
        self.i = j + 1
        return s


NOTE_KEYS = re.compile(r"^_?(source|sources|source_url|_source\w*|ref|reference|references|citation|provenance|notes?|description|comment|_comment)$")
SUBJECT_KEYS = ("id", "machine_id", "tool_id", "post_id", "name")
COLLECTION_KEYS = {"machines", "presets", "processors", "posts", "tools", "profiles", "materials", "dialects",
                   "machine_profiles", "post_profiles", "bits", "species"}
SUBJECT_KEYS_PY = ("machine_id", "id", "tool_id", "post_id", "name", "key", "material")
#: Container keys whose children are named subjects (dict of dicts).
JSON_SOFTWARE_KEYS = re.compile(r"(?i)^(version|schema_version|_?meta|priority|sort|order|index|atc_position|t|tool_number|line_number_start|line_number_increment)$")


def json_rows(rel: str, text: str, slice_id: str, cfg: dict[str, Any]) -> tuple[list[Row], list[Excluded], list[tuple[str, int, str]]]:
    tree = JsonScanner(text).parse()
    rows: list[Row] = []
    excluded: list[Excluded] = []
    strings: list[tuple[str, int, str]] = []  # (path, line, text) for G-code strings
    file_notes: list[tuple[str, str]] = []
    if tree[0] == "obj":
        for k, v in tree[2]:
            if k in ("_meta", "meta") and v[0] == "obj":
                for mk, mv in v[2]:
                    if mv[0] == "str" and NOTE_KEYS.match(mk):
                        file_notes.append((f"_meta.{mk}", mv[2]))
            elif v[0] == "str" and NOTE_KEYS.match(k):
                file_notes.append((k, v[2]))

    def walk(node: Any, path: list[str], subject: str, notes: list[tuple[str, str]], qbase: int = 0,
             in_collection: bool = False) -> None:
        kind, line, val = node
        if kind == "obj":
            local = [(f"{'.'.join(path) or 'root'}.{k}", v[2]) for k, v in val if v[0] == "str" and NOTE_KEYS.match(k)]
            d = dict(val)
            own = next((d[k][2] for k in SUBJECT_KEYS if k in d and d[k][0] == "str"), None)
            if own is None and in_collection and path and not path[-1].startswith("[") and path[-1] not in COLLECTION_KEYS:
                own = path[-1]  # dict of named subjects: machines.<id>, presets.<id>, <post id> at root
            subj, base = subject, qbase
            if own is not None:
                slot = f"T{d['t'][2]} " if "t" in d and d["t"][0] == "num" else ""
                subj = f"{subject} / {slot}{own}" if subject else f"{slot}{own}"
                base = len(path)
            obj_notes = local + notes
            # this object is a collection of named subjects when it is the root or a known collection key
            # and every child is an object
            is_coll = (not path or path[-1] in COLLECTION_KEYS) and bool(val) and all(
                v[0] == "obj" for k, v in val if not k.startswith("_"))
            for k, v in val:
                walk(v, path + [k], subj, obj_notes, base, is_coll and not k.startswith("_"))
            name_check(val, path, line)
        elif kind == "arr":
            for i, v in enumerate(val):
                walk(v, path + [f"[{i}]"], subject, notes, qbase)
        elif kind == "num":
            q = ".".join(p for p in path[qbase:] if not p.startswith("[")) or ".".join(p for p in path if not p.startswith("["))
            leaf = path[-1] if path else ""
            if leaf.startswith("["):
                leaf = next((p for p in reversed(path) if not p.startswith("[")), "")
            if JSON_SOFTWARE_KEYS.match(leaf) or SOFTWARE_NAME_RE.search(leaf) or any(p in ("_meta", "meta") for p in path):
                why = "identifier: tool slot / position" if leaf in ("t", "atc_position", "tool_number") else f"software key ({leaf})"
                excluded.append(Excluded(rel, line, fmt(val), why, ".".join(path)))
                return
            scoped = [(f"note {k}", t) for k, t in notes] + [(f"file note {k}", t) for k, t in file_notes]
            prov, ev, markers = classify_text(scoped)
            if (rel, line) in CHECKED:
                prov, ev = "SOURCED", CHECKED[(rel, line)]
            unit = unit_for(leaf)
            if not unit:
                parent = next((p for p in reversed(path[:-1]) if not p.startswith("[")), "")
                unit = unit_for(parent)
            rows.append(Row(
                slice=slice_id, tier=cfg["tier"], tier_basis=cfg["tier_basis"], file=rel, line=line,
                symbol=".".join(path), subject=subject, quantity=q, value=fmt(val), unit=unit, provenance=prov,
                evidence=ev, markers=markers, flags="0/1 in a value position" if val in (0, 1) else "",
                kind="json", key=leaf,
            ))
        elif kind == "str" and GCODE_HINT.search(val):
            for m in GCODE_WORD.finditer(val):
                rows.append(Row(
                    slice=slice_id, tier=cfg["tier"], tier_basis=cfg["tier_basis"], file=rel, line=line,
                    symbol=".".join(path), subject=subject, quantity=f"G-code word {m.group(1)} in {clip(repr(val), 50)}",
                    value=m.group(2), unit=GCODE_UNITS.get(m.group(1), ""),
                    provenance=classify_text([(f"note {k}", t) for k, t in notes] + [(f"file note {k}", t) for k, t in file_notes])[0],
                    evidence=classify_text([(f"note {k}", t) for k, t in notes] + [(f"file note {k}", t) for k, t in file_notes])[1],
                    flags="number inside a G-code string", kind="json", key=path[-1] if path else "",
                ))

    name_flags: dict[int, str] = {}
    frac_flags: dict[int, str] = {}

    def name_check(val: list[tuple[str, Any]], path: list[str], line: int) -> None:
        """Flag a tool whose name states a diameter that its diameter field does not hold."""
        d = dict((k, v) for k, v in val)
        name = d.get("name")
        dia_key = next((k for k in ("dia_mm", "diameter_mm", "diameter") if k in d and d[k][0] == "num"), None)
        if not dia_key:
            return
        dia = d[dia_key][2]
        if 0 < dia <= 1.5 and abs(dia * 64 - round(dia * 64)) < 1e-9 and dia_key.endswith("_mm"):
            frac_flags[d[dia_key][1]] = (f"{dia_key} = {fmt(dia)} is an exact n/64 inch figure ({fmt(dia * 25.4)} mm if inches); "
                                         "a lead, not a verdict" + ("; 1.0/1.5 are ambiguous" if dia in (1.0, 1.5) else ""))
        if not name or name[0] != "str":
            return
        nm = name[2]
        cutter: list[tuple[float, float]] = []  # (mm, inches as written)
        shank: list[float] = []
        for m in re.finditer(r'(\d+)/(\d+)\s*(?:"|in\b|inch)(\s*shank)?', nm, re.I):
            inch = int(m.group(1)) / int(m.group(2))
            (shank.append(round(inch * 25.4, 4)) if m.group(3) else cutter.append((round(inch * 25.4, 4), inch)))
        for m in re.finditer(r"(\d+(?:\.\d+)?)\s*mm\b(\s*shank)?", nm, re.I):
            (shank.append(float(m.group(1))) if m.group(2) else cutter.append((float(m.group(1)), -1.0)))
        if not cutter or any(abs(mm - dia) <= 0.01 for mm, _ in cutter):
            return
        notes = [f"name {nm!r} states cutter {', '.join(fmt(mm) for mm, _ in cutter)} mm; {dia_key} = {fmt(dia)}"]
        if any(inch > 0 and abs(inch - dia) < 1e-6 for _, inch in cutter):
            notes.append("value equals the stated size in inches: inch value under an mm key")
        elif any(abs(s_ - dia) <= 0.01 for s_ in shank):
            notes.append("value equals the stated shank size")
        name_flags[d[dia_key][1]] = "; ".join(notes)

    walk(tree, [], "", [])
    for r in rows:
        if r.key in ("dia_mm", "diameter_mm", "diameter"):
            r.flags = "; ".join(filter(None, [r.flags, name_flags.get(r.line, ""), frac_flags.get(r.line, "")]))
    return rows, excluded, strings


# --------------------------------------------------------------------------
# Reader index
# --------------------------------------------------------------------------


@dataclass
class ModInfo:
    rel: str
    module: str
    imports_from: dict[str, tuple[str, str]] = field(default_factory=dict)  # local name -> (module, name)
    imports_mod: dict[str, str] = field(default_factory=dict)  # local alias -> module
    name_uses: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))
    attr_uses: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))
    str_uses: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))
    calls: list[tuple[str, str, frozenset[str], int, bool, str]] = field(default_factory=list)
    dynamic: bool = False


def module_name(rel: str) -> str:
    p = rel[:-3] if rel.endswith(".py") else rel
    for prefix in ("services/api/", "services/blueprint-import/", "services/photo-vectorizer/"):
        if p.startswith(prefix):
            p = p[len(prefix):]
            break
    p = p.replace("/", ".")
    return p[:-9] if p.endswith(".__init__") else p


def resolve_from(module: str, level: int, target: str | None, is_pkg: bool) -> str:
    if level == 0:
        return target or ""
    parts = module.split(".")
    base = parts if is_pkg else parts[:-1]
    base = base[: len(base) - (level - 1)] if level > 1 else base
    return ".".join(base + ([target] if target else []))


class Index:
    def __init__(self, repo: Path):
        self.repo = repo
        self.mods: dict[str, ModInfo] = {}
        self.by_rel: dict[str, ModInfo] = {}
        for root in READER_ROOTS:
            for p in sorted((repo / root).rglob("*.py")):
                rel = p.relative_to(repo).as_posix()
                if READER_SKIP.search(rel):
                    continue
                try:
                    tree = ast.parse(p.read_text(encoding="utf-8", errors="replace"))
                except SyntaxError:
                    continue
                mi = ModInfo(rel, module_name(rel))
                self._scan(mi, tree, rel.endswith("__init__.py"))
                self.mods.setdefault(mi.module, mi)
                self.by_rel[rel] = mi

    @staticmethod
    def _scan(mi: ModInfo, tree: ast.AST, is_pkg: bool) -> None:
        stack: list[str] = []

        def visit(node: ast.AST) -> None:
            pushed = False
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                stack.append(node.name)
                pushed = True
            q = ".".join(stack) or "<module>"
            if isinstance(node, ast.ImportFrom):
                base = resolve_from(mi.module, node.level, node.module, is_pkg)
                for a in node.names:
                    mi.imports_from[a.asname or a.name] = (base, a.name)
            elif isinstance(node, ast.Import):
                for a in node.names:
                    mi.imports_mod[a.asname or a.name.split(".")[0]] = a.name if a.asname else a.name.split(".")[0]
                    mi.imports_mod[a.name] = a.name
            elif isinstance(node, ast.Name):
                mi.name_uses[node.id].add(q)
            elif isinstance(node, ast.Attribute):
                mi.attr_uses[node.attr].add(q)
            elif isinstance(node, ast.Constant) and isinstance(node.value, str) and len(node.value) < 200:
                mi.str_uses[node.value].add(q)
            elif isinstance(node, ast.Call):
                cn = call_name(node)
                if cn in ("getattr", "setattr") or any(k.arg is None for k in node.keywords):
                    mi.dynamic = True
                kws = frozenset(k.arg for k in node.keywords if k.arg)
                star = any(k.arg is None for k in node.keywords) or any(isinstance(a, ast.Starred) for a in node.args)
                base = ast.unparse(node.func.value) if isinstance(node.func, ast.Attribute) else ""
                mi.calls.append((cn, q, kws, len(node.args), star, base))
            for ch in ast.iter_child_nodes(node):
                visit(ch)
            if pushed:
                stack.pop()

        visit(tree)

    # ---- helpers ----------------------------------------------------------
    def importers_of(self, module: str, name: str) -> list[tuple[ModInfo, str]]:
        """Modules that bind `name` from `module` (from-import), with the local name."""
        out = []
        pkg = module.rsplit(".", 1)[0] if "." in module else ""
        for mi in self.mods.values():
            for local, (src, nm) in mi.imports_from.items():
                if nm == name and (src == module or src == pkg and False):
                    out.append((mi, local))
                elif src == module and nm == "*":
                    out.append((mi, name))
        return out

    def module_importers(self, module: str) -> list[tuple[ModInfo, str]]:
        """Modules that import `module` itself (import x.y as z / from x import y)."""
        out = []
        head, _, tail = module.rpartition(".")
        for mi in self.mods.values():
            for local, full in mi.imports_mod.items():
                if full == module:
                    out.append((mi, local))
            for local, (src, nm) in mi.imports_from.items():
                if src == head and nm == tail:
                    out.append((mi, local))
        return out


def kind_of(rel: str) -> str:
    r = rel.lower()
    name = r.rsplit("/", 1)[-1]
    if re.search(r"/(cam|cam_core|generators|toolpath|saw_lab|rmos|posts|post)/", r) or re.search(r"gcode|toolpath|post_|_post|feeds|machine", name):
        return "CAM"
    if "/calculators/" in r or "/instrument_geometry/" in r or "ltb_calculators" in r:
        return "calculator"
    if "model_seeding" in r or "/seed" in r:
        return "seed"
    if "/routers/" in r or "/api_v1/" in r or "router" in name:
        return "display"
    if r.startswith("scripts/"):
        return "script"
    return "other"


LOADERS_NAME = "<slice>_LOADERS.csv"
json_loaders: dict[str, list[tuple[ModInfo, str]]] = {}


def trace(rows: list[Row], idx: Index, repo: Path) -> None:
    for r in rows:
        loader_kinds: set[str] = set()
        readers: list[tuple[str, str]] = []  # (module rel, qualname + note)
        reason = ""
        mi = idx.by_rel.get(r.file)
        if r.kind == "json":
            if r.file not in json_loaders:
                base = r.file.rsplit("/", 1)[-1]
                hits = []
                jdir = r.file.rsplit("/", 1)[0]
                for m in idx.mods.values():
                    for s_, qs in m.str_uses.items():
                        if base in s_:
                            hits.extend((m, f"{q} (names the file)") for q in qs)
                    # directory loader: a module in the same package tree that names one of the
                    # file's directories and globs *.json
                    mdir = m.rel.rsplit("/", 1)[0]
                    globs = set().union(*(m.str_uses[g] for g in ("*.json", "**/*.json") if g in m.str_uses)) if any(
                        g in m.str_uses for g in ("*.json", "**/*.json")) else set()
                    if globs and jdir.startswith(mdir + "/"):
                        first = jdir[len(mdir) + 1:].split("/")[0]
                        q_dir = m.str_uses.get(first, set())
                        if q_dir & globs or "<module>" in q_dir:
                            hits.extend((m, f"{q} (globs *.json under '{first}/')") for q in sorted(globs))
                json_loaders[r.file] = hits
            loaders = json_loaders[r.file]
            if not loaders:
                reason = "no module names this file"
            if loaders:
                # the loader list is the same for every row of the file: it is written once to
                # <slice>_LOADERS.csv and referenced here (deduplicated, not dropped)
                readers.append(("", f"file loaders: {len(loaders)} listed for {r.file.rsplit('/', 1)[-1]} in {LOADERS_NAME}"))
                loader_kinds = {kind_of(m.rel) for m, _ in loaders}
            key = r.key
            if key and loaders:
                near = {m.module for m, _ in loaders}
                fan = set(near)
                for mod in list(near):
                    for m2, _ in idx.module_importers(mod):
                        fan.add(m2.module)
                    for m2 in idx.mods.values():
                        if any(src == mod for src, _ in m2.imports_from.values()):
                            fan.add(m2.module)
                key_hits = []
                for mod in sorted(fan):
                    m = idx.mods[mod]
                    for q in sorted(m.str_uses.get(key, ())) + sorted(m.attr_uses.get(key, ())):
                        key_hits.append((m.rel, f"{q} (key '{key}')"))
                readers.extend(key_hits)
                if not key_hits:
                    r.flags = "; ".join(filter(None, [r.flags, f"key '{key}' not read by name in the loaders or their importers"]))
        elif mi is None:
            reason = "defining module not indexed"
        elif r.kind in ("module_const", "dict_value@module_const", "call_arg@module_const", "inline@module_const") or r.kind.endswith("module_const"):
            name = r.owner
            for q in sorted(mi.name_uses.get(name, ())):
                readers.append((mi.rel, q))
            for m, local in idx.importers_of(mi.module, name):
                for q in sorted(m.name_uses.get(local, ())):
                    readers.append((m.rel, q))
            for m, local in idx.module_importers(mi.module):
                if name in m.attr_uses:
                    for q in sorted(m.attr_uses[name]):
                        readers.append((m.rel, f"{q} ({local}.{name})"))
            readers = [x for x in readers if not (x[0] == mi.rel and x[1] == "<module>")]
            if not readers:
                reason = ("never referenced by name anywhere in the reader roots (dead value, static trace)"
                          + ("; the module also uses dynamic access" if mi.dynamic else ""))
        elif r.kind in ("class_attr", "dict_value", "dict_value@class_attr") and r.key in ("model_config", "Config", "schema_extra", "json_schema_extra"):
            readers.append((mi.rel, f"{r.owner} (FastAPI/OpenAPI schema example: docs only)"))
            r.flags = "; ".join(filter(None, [r.flags, "OpenAPI example payload, not a default"]))
        elif r.kind == "class_attr":
            cls, attr = r.owner, r.key
            mods = [(mi, cls)] + idx.importers_of(mi.module, cls)
            for m, local in mods:
                for q in sorted(m.attr_uses.get(attr, ())):
                    readers.append((m.rel, f"{q} (.{attr})"))
                for cn, q, kws, npos, star, _b in m.calls:
                    if cn == local and attr not in kws and not star:
                        readers.append((m.rel, f"{q} (builds {cls} without {attr}: gets this default)"))
            if not readers:
                reason = f"no read of .{attr} found in modules that name {cls}" + (" (dynamic access)" if mi.dynamic else "")
        elif r.kind == "param_default":
            fname = r.owner.rsplit(".", 1)[-1]
            readers.append((mi.rel, f"{r.owner} (default used when {r.key} is omitted)"))
            pos_index = _param_index(repo / r.file, r.owner, r.key)
            cands = [(mi, fname)] + idx.importers_of(mi.module, fname)
            seen = set()
            for m, local in cands:
                for cn, q, kws, npos, star, base in m.calls:
                    if cn != local or (m.rel, q) in seen:
                        continue
                    if r.key in kws or star or (pos_index is not None and npos > pos_index):
                        continue
                    seen.add((m.rel, q))
                    readers.append((m.rel, f"{q} (calls {fname} without {r.key})"))
            # method calls by attribute name in modules that import the defining module's names
            if "." in r.owner:
                cls = r.owner.split(".")[0]
                for m, local in idx.importers_of(mi.module, cls):
                    for cn, q, kws, npos, star, base in m.calls:
                        if cn == fname and r.key not in kws and not star and (pos_index is None or npos < pos_index) and (m.rel, q) not in seen:
                            seen.add((m.rel, q))
                            readers.append((m.rel, f"{q} (.{fname}() without {r.key}; name match)"))
        else:
            readers.append((mi.rel, f"{r.owner} (uses it directly)"))
        # dedupe, keep order
        seen_r = set()
        out = []
        for rel, q in readers:
            if (rel, q) in seen_r:
                continue
            seen_r.add((rel, q))
            out.append((rel, q))
        r.readers = " | ".join(f"{module_name(rel)}:{q}" if rel else q for rel, q in out)
        r.reader_kinds = ",".join(sorted({kind_of(rel) for rel, _ in out if rel} | loader_kinds))
        r.untraced = "" if out else f"untraced: {reason or 'no static reader found'}"


def _param_index(path: Path, owner: str, param: str) -> int | None:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except (SyntaxError, OSError):
        return None
    parts = owner.split(".")
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == parts[-1]:
            names = [a.arg for a in node.args.posonlyargs + node.args.args]
            if param in names:
                i = names.index(param)
                return i - 1 if names and names[0] in ("self", "cls") else i
            return None
    return None


# --------------------------------------------------------------------------
# Conflicts
# --------------------------------------------------------------------------

QTY_SYNONYMS = {
    "max_spindle_rpm": "rpm_max", "max_rpm": "rpm_max", "spindle_max_rpm": "rpm_max", "rpm_max": "rpm_max",
    "min_spindle_rpm": "rpm_min", "min_rpm": "rpm_min", "spindle_min_rpm": "rpm_min",
    "travel_x_mm": "travel_x", "max_x_mm": "travel_x", "x_mm": "travel_x", "travel_x": "travel_x", "x_travel_mm": "travel_x",
    "travel_y_mm": "travel_y", "max_y_mm": "travel_y", "y_mm": "travel_y", "travel_y": "travel_y", "y_travel_mm": "travel_y",
    "travel_z_mm": "travel_z", "max_z_mm": "travel_z", "z_mm": "travel_z", "travel_z": "travel_z", "z_travel_mm": "travel_z",
    "max_feed_xy_mm_min": "feed_xy_max", "max_feed_xy": "feed_xy_max", "max_feed_mm_min": "feed_max",
    "max_feed_z_mm_min": "feed_z_max", "rapid_feed_mm_min": "rapid", "rapid": "rapid", "max_rapid_mm_min": "rapid",
    "safe_z_mm": "safe_z", "safe_z": "safe_z", "safe_z_default": "safe_z",
    "dia_mm": "diameter", "diameter_mm": "diameter", "diameter": "diameter",
    "feed_mm_min": "feed", "feed_xy": "feed", "feed": "feed", "plunge_mm_min": "plunge", "feed_z": "plunge",
    "spindle_rpm": "rpm", "rpm": "rpm",
}


#: Ids that may name one physical machine. Grouped by name only: UNCONFIRMED, so a value
#: difference inside a group is reported as a possible conflict, not a confirmed one.
SUBJECT_ALIASES = {
    "bcam2030a": "bcam-2030 family (alias by name, unconfirmed)",
    "bcm2030ca": "bcam-2030 family (alias by name, unconfirmed)",
    "bcamcnc2030ca": "bcam-2030 family (alias by name, unconfirmed)",
}
QTY_PATTERNS = [
    (re.compile(r"^(?:work_envelope|travel)_?([xyz])(?:_mm)?$|^([xyz])_travel(?:_mm)?$|^max_([xyz])_mm$"), "travel_{}"),
    (re.compile(r"^axes_([xyz])_max_feed(?:_mm_min)?$"), "feed_{}_max"),
    (re.compile(r"^axes_([xyz])_max_rapid(?:_mm_min)?$"), "rapid_{}"),
    (re.compile(r"^spindle_(max|min)_rpm$"), "rpm_{}"),
]


def norm_subject(s: str) -> str:
    leaf = s.split(" / ")[0]
    key = re.sub(r"[^a-z0-9]", "", leaf.lower())
    alias = SUBJECT_ALIASES.get(key)
    rest = re.sub(r"[^a-z0-9/]", "", s.lower().split(" / ", 1)[1]) if " / " in s else ""
    return (alias or key) + ("/" + rest if rest else "")


def norm_qty(q: str) -> str:
    flat = q.lower().replace(".", "_")
    for rx, out in QTY_PATTERNS:
        m = rx.match(flat)
        if m:
            return out.format(next(g for g in m.groups() if g))
    if flat in QTY_SYNONYMS:
        return QTY_SYNONYMS[flat]
    leaf = q.rsplit(".", 1)[-1].lower()
    return QTY_SYNONYMS.get(leaf, leaf if "." not in q else flat)


#: Ledger rows (services/api/tests/pocket_open_items.json). The two new class ids are set when the PR
#: is cut: after the highest id on main, skipping 143-147 held by the ledger PR #575.
LEDGER_UNIT_LABEL = 148  # a stored value's unit label contradicts the value
LEDGER_UNREAD = 149  # a cut value is stored where no code reads it
LEDGER_DUPLICATE = "134"  # one quantity stored several ways (existing class, pointed to)
LEDGER_PLACEHOLDER = "146"  # values their own file calls placeholders (existing class, pointed to)


def assign_ledger(rows: list[Row]) -> None:
    for r in rows:
        refs = []
        if "inch value under an mm key" in r.flags:
            refs.append(f"{LEDGER_UNIT_LABEL} (confirmed by the name)")
        elif "n/64 inch" in r.flags:
            refs.append(f"{LEDGER_UNIT_LABEL} (lead)")
        if r.untraced and ("no module names this file" in r.untraced or "dead value" in r.untraced
                           or ("no read of" in r.untraced and "dynamic" not in r.untraced)):
            refs.append(str(LEDGER_UNREAD))
        if r.conflicts:
            refs.append(LEDGER_DUPLICATE + (" (possible)" if r.conflicts.startswith("[possible") else ""))
        if r.provenance == "PLACEHOLDER":
            refs.append(LEDGER_PLACEHOLDER)
        r.ledger = "; ".join(refs)


def find_conflicts(rows: list[Row]) -> None:
    groups: dict[tuple[str, str], list[Row]] = defaultdict(list)
    for r in rows:
        if not r.subject or r.subject.endswith(" default") or r.quantity.startswith(("G-code word", "compare ", "return of")) or "(arg" in r.quantity:
            continue
        groups[(norm_subject(r.subject), norm_qty(r.quantity))].append(r)
    for (subj, _q), rs in groups.items():
        files = {r.file for r in rs}
        if len(files) < 2 or len({_numeq(r) for r in rs}) < 2:
            continue
        tag = "[possible: alias unconfirmed] " if "unconfirmed" in subj else ""
        for r in rs:
            others = [f"{o.file}:{o.line} {o.subject}={o.value}{(' ' + o.unit) if o.unit else ''}"
                      for o in rs if o.file != r.file and _numeq(o) != _numeq(r)]
            if others:
                r.conflicts = tag + " | ".join(others)


def _numeq(r: Row) -> float:
    """Value in a comparable unit (inches to mm); exact otherwise."""
    v = float(r.value)
    return round(v * 25.4, 4) if r.unit == "in" else round(v, 6)


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()


def members(repo: Path, globs: Iterable[str]) -> list[str]:
    out: set[str] = set()
    for g in globs:
        for p in repo.glob(g):
            if p.is_file() and "__pycache__" not in p.parts:
                out.add(p.relative_to(repo).as_posix())
    return sorted(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--slice", required=True, choices=sorted(SLICES))
    ap.add_argument("--baseline", required=True, help="commit the census describes")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--out", default="docs/audits/number_provenance")
    a = ap.parse_args(argv)
    repo = Path(a.repo).resolve()
    cfg = SLICES[a.slice]
    baseline = git(repo, "rev-parse", a.baseline)
    files = members(repo, cfg["members"])
    changed = git(repo, "diff", "--name-only", baseline, "--", *files, *READER_ROOTS).splitlines()
    # what the census reads: the slice members, and the Python files of the reader roots (tests excluded)
    read = [f for f in changed if f in files or (f.endswith(".py") and not READER_SKIP.search(f))]
    if read:
        print(f"refusing: files the census reads differ from baseline {baseline[:10]} "
              f"(line numbers would not match): {', '.join(read[:10])}", file=sys.stderr)
        return 2

    rows: list[Row] = []
    excluded: list[Excluded] = []
    for rel in files:
        text = (repo / rel).read_text(encoding="utf-8", errors="replace")
        if rel.endswith(".py"):
            ex = PyExtractor(PyFile(rel, text), module_name(rel), a.slice, cfg)
            ex.run()
            rows += ex.rows
            excluded += ex.excluded
        elif rel.endswith(".json"):
            jr, je, _ = json_rows(rel, text, a.slice, cfg)
            rows += jr
            excluded += je

    idx = Index(repo)
    global LOADERS_NAME
    LOADERS_NAME = f"{a.slice.replace('-', '_')}_LOADERS.csv"
    trace(rows, idx, repo)
    find_conflicts(rows)
    assign_ledger(rows)
    rows.sort(key=lambda r: (r.file, r.line, r.symbol, r.quantity))
    excluded.sort(key=lambda e: (e.file, e.line))

    out = repo / a.out
    out.mkdir(parents=True, exist_ok=True)
    stem = a.slice.replace("-", "_")
    head = [
        f"# WO-PROVENANCE-1 number provenance census, slice {a.slice}: {cfg['title']}",
        f"# baseline_commit={baseline} (values and line numbers are as of this commit)",
        "# generated_by=scripts/audits/number_provenance_census.py; read-only census, nothing fixed",
    ]
    with open(out / f"{stem}.csv", "w", encoding="utf-8", newline="") as fh:
        fh.write("\n".join(head) + "\n")
        w = csv.DictWriter(fh, fieldnames=CSV_FIELDS, extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({k: getattr(r, k) for k in CSV_FIELDS})
    with open(out / f"{stem}_LOADERS.csv", "w", encoding="utf-8", newline="") as fh:
        fh.write("\n".join(head[:2] + ["# modules that load each data file of the slice (rows reference this table)"]) + "\n")
        w3 = csv.writer(fh, lineterminator="\n")
        w3.writerow(["data_file", "loader_module", "loader", "reader_kind"])
        for f in sorted(json_loaders):
            for m, q in json_loaders[f]:
                w3.writerow([f, module_name(m.rel), q, kind_of(m.rel)])
    with open(out / f"{stem}_EXCLUDED.csv", "w", encoding="utf-8", newline="") as fh:
        fh.write("\n".join(head[:2] + ["# literals left out of the census, with the reason"]) + "\n")
        w2 = csv.writer(fh, lineterminator="\n")
        w2.writerow(["file", "line", "value", "reason", "context"])
        for e in excluded:
            w2.writerow([e.file, e.line, e.value, e.reason, e.context])

    by_prov: dict[str, int] = defaultdict(int)
    for r in rows:
        by_prov[r.provenance] += 1
    reasons: dict[str, int] = defaultdict(int)
    for e in excluded:
        reasons[re.sub(r"\s*\(.*", "", e.reason)] += 1
    print(f"slice {a.slice} baseline {baseline[:10]}: {len(files)} files, {len(rows)} rows, {len(excluded)} excluded")
    print("provenance:", dict(sorted(by_prov.items())))
    print("untraced:", sum(1 for r in rows if r.untraced))
    print("conflicts:", sum(1 for r in rows if r.conflicts))
    led: dict[str, int] = defaultdict(int)
    for r in rows:
        for ref in filter(None, r.ledger.split("; ")):
            led[ref] += 1
    print("ledger refs:", dict(sorted(led.items())))
    print("excluded by reason:", dict(sorted(reasons.items(), key=lambda x: -x[1])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
