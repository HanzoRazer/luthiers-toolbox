"""Output sweep (POCKET-R8a2): judge every G-code route's finished output.

Cases come from the code, nothing hand-listed:
- routes: the manufacturing-output inventory's confirmed G-code routes;
- posts: every id in app/assets/post_profiles.json, for a route whose
  request has a post_id (or post) field;
- modes: every value of an enum field named ``mode`` in the request
  (top level or one object deep).
A route's request is built only from its schema: example, default or enum
values. A DXF upload gets STANDARD_DXF. Anything else it cannot fill makes
the case INCONCLUSIVE.

Each route's own gate is opened inside the test only (readiness record, or
the manufacturing-output evaluator of the gate function it calls).

Every program returned (body, ``*gcode*`` JSON fields, every zip member) is
read by tests/_gcode_judge.read_program with its post's controller. Only
GRBL's code list is modelled; any other controller, or a route that names
none, is INCONCLUSIVE for codes (structural faults are still found).

Outcome rules (compare()): an issue nobody listed is red; an issue whose
open-items row is CLOSED is red; a listed issue (open row) that no longer
happens is red until the row is closed. INCONCLUSIVE is an issue like any
other: it passes only while listed against an open row.
"""
from __future__ import annotations

import fnmatch
import importlib
import inspect
import io
import json
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from _gcode_judge import read_program

API = Path(__file__).resolve().parents[1]
INVENTORY = API / "governance" / "manufacturing_output_inventory.json"
POSTS = API / "app" / "assets" / "post_profiles.json"
LEDGER = Path(__file__).resolve().parent / "output_sweep_ledger.json"
OPEN_ITEMS = Path(__file__).resolve().parent / "pocket_open_items.json"
SWEPT = {"CONFIRMED_EMITTER", "CONFIRMED_DELEGATE"}
POST_FIELDS = ("post_id", "post")
PROSE_KEYS = {"reason", "evidence", "detail", "message", "exit_condition", "error"}
MODELLED_CONTROLLERS = {"GRBL"}


def _standard_dxf() -> bytes:
    """A 100 x 60 mm pocket with a 20 x 20 island, in mm ($INSUNITS 4)."""
    import ezdxf

    doc = ezdxf.new("R2000")
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (100, 0), (100, 60), (0, 60)], close=True)
    msp.add_lwpolyline([(40, 20), (60, 20), (60, 40), (40, 40)], close=True)
    s = io.StringIO()
    doc.write(s)
    return s.getvalue().encode()


def gcode_rows() -> List[dict]:
    rows = json.loads(INVENTORY.read_text(encoding="utf-8"))["rows"]
    return [r for r in rows if r["classification"] in SWEPT]


def post_ids() -> List[str]:
    return [p["id"] for p in json.loads(POSTS.read_text(encoding="utf-8"))]


# --- requests from the schema ------------------------------------------------

def _resolve(spec: dict, s: dict) -> dict:
    if "$ref" in s:
        return spec["components"]["schemas"][s["$ref"].split("/")[-1]]
    return s


def _object_example(spec: dict, s: dict) -> Tuple[bool, Any]:
    out = {}
    for name in s.get("required", []):
        ok, v = example(spec, s["properties"][name])
        if not ok:
            return False, name
        out[name] = v
    return True, out


def example(spec: dict, s: dict) -> Tuple[bool, Any]:
    """(True, value) built from the schema alone, or (False, what is missing)."""
    # A route-level example sits next to the $ref (Body(examples=...) on a shared model).
    if "$ref" in s and isinstance(s.get("examples"), list) and s["examples"]:
        return True, s["examples"][0]
    s = _resolve(spec, s)
    if "example" in s or "default" in s:
        return True, s.get("example", s.get("default"))
    if isinstance(s.get("examples"), list) and s["examples"]:
        return True, s["examples"][0]
    if "enum" in s:
        return True, s["enum"][0]
    if "anyOf" in s:
        if any(sub.get("type") == "null" for sub in s["anyOf"]):
            return True, None
        return example(spec, s["anyOf"][0])
    if s.get("type") == "object" or "properties" in s:
        return _object_example(spec, s)
    return False, s.get("title") or s.get("type", "?")


def _body_schema(spec: dict, op: dict) -> Tuple[Optional[str], dict]:
    content = op.get("requestBody", {}).get("content", {})
    for kind in ("application/json", "multipart/form-data", "application/x-www-form-urlencoded"):
        if kind in content:
            raw = content[kind]["schema"]
            # Keep a route-level example that sits next to the $ref (see example()).
            return kind, raw if raw.get("examples") else _resolve(spec, raw)
    return None, {}


def _form(spec: dict, path: str, schema: dict) -> Tuple[Optional[dict], str]:
    data, files = {}, {}
    for name in schema.get("required", []):
        prop = _resolve(spec, schema["properties"][name])
        if prop.get("format") == "binary" or prop.get("contentMediaType"):
            if "dxf" not in path.lower():
                return None, f"file field {name!r} has no standard input"
            files[name] = ("sweep.dxf", _standard_dxf(), "application/dxf")
            continue
        ok, v = example(spec, prop)
        if not ok:
            return None, f"form field {name!r} has no example"
        data[name] = str(v)
    return {"data": data, "files": files}, ""


def base_request(spec: dict, path: str) -> Tuple[Optional[dict], str]:
    """Request kwargs for TestClient.post, or (None, why it cannot be built)."""
    op = spec["paths"].get(path, {}).get("post")
    if op is None:
        return None, "route is not in the OpenAPI schema"
    for prm in op.get("parameters", []):
        if prm.get("required") and not example(spec, prm.get("schema", {}))[0]:
            return None, f"{prm['in']} parameter {prm['name']!r} has no example"
    params = {p["name"]: example(spec, p.get("schema", {}))[1] for p in op.get("parameters", []) if p.get("required")}
    kind, schema = _body_schema(spec, op)
    if kind == "application/json":
        ok, v = example(spec, schema)
        return ({"json": v, "params": params}, "") if ok else (None, f"json field {v!r} has no example")
    if kind:
        kw, why = _form(spec, path, schema)
        return (dict(kw, params=params), "") if kw else (None, why)
    return {"params": params}, ""


def _mode_fields(spec: dict, schema: dict) -> List[Tuple[Tuple[str, ...], List[Any]]]:
    """Every enum field named mode: at the top level or one object deep."""
    found = []
    for name, prop in schema.get("properties", {}).items():
        options = [_resolve(spec, prop)] + [_resolve(spec, s) for s in prop.get("anyOf", [])]
        for sub in options:
            if name == "mode" and "enum" in sub:
                found.append(((name,), list(sub["enum"])))
            for inner, iprop in sub.get("properties", {}).items():
                ienum = _resolve(spec, iprop).get("enum")
                if inner == "mode" and ienum:
                    found.append(((name, inner), list(ienum)))
    return found


@dataclass
class Case:
    path: str
    post: Optional[str] = None
    mode: Optional[str] = None
    request: Optional[dict] = None
    why: str = ""

    @property
    def id(self) -> str:
        return f"{self.path} post={self.post or '-'} mode={self.mode or '-'}"


def _with(request: dict, field_path: Tuple[str, ...], value: Any) -> dict:
    """A copy of ``request`` with one field (path into the JSON body, or a form field) set."""
    req = json.loads(json.dumps({k: v for k, v in request.items() if k != "files"}))
    req["files"] = request.get("files", {})
    if "json" in req:
        node = req["json"]
        for part in field_path[:-1]:
            if not isinstance(node.get(part), dict):
                node[part] = {}
            node = node[part]
        node[field_path[-1]] = value
    else:
        req.setdefault("data", {})[field_path[-1]] = str(value)
    return req


def cases_for(spec: dict, path: str) -> List[Case]:
    request, why = base_request(spec, path)
    if request is None:
        return [Case(path, why=why)]
    op = spec["paths"][path]["post"]
    schema = _resolve(spec, _body_schema(spec, op)[1])
    props = schema.get("properties", {})
    post_field = next((f for f in POST_FIELDS if f in props), None)
    posts = post_ids() if post_field else [None]
    modes = _mode_fields(spec, schema) if "json" in request else []
    cases = []
    for post in posts:
        req = _with(request, (post_field,), post) if post_field else request
        if not modes:
            cases.append(Case(path, post, None, req))
        for field_path, values in modes:
            cases += [Case(path, post, str(v), _with(req, field_path, v)) for v in values]
    return cases


# --- opening a route's own gate, inside one test -------------------------------

def _permit(*, tool_id, req, context=None):
    return {"tool_id": tool_id, "risk_level": "GREEN", "warnings": ["output-sweep-test-only"], "score": 1}


class _MemoryStore:
    def __init__(self) -> None:
        self.saved: list = []

    def put(self, artifact):
        self.saved.append(artifact)
        return artifact


def _gate_functions(row: dict) -> List[Any]:
    from app.ci.manufacturing_output_ast import _AUTHORITY

    module_name, _, name = row["handler"].rpartition(".")
    module = importlib.import_module(module_name)
    source = inspect.getsource(inspect.unwrap(getattr(module, name)))
    return [getattr(module, g) for g in _AUTHORITY if re.search(rf"\b{g}\(", source) and hasattr(module, g)]


def open_gate(monkeypatch, row: dict) -> None:
    """Open exactly this route's recorded gate. Restored by monkeypatch."""
    layer = row["authority_layer"]
    if layer == "readiness":
        import app.cam.generator_readiness as readiness
        from app.cam.generator_readiness import GeneratorReadiness, GeneratorReadinessRecord

        records = dict(readiness.GENERATOR_READINESS)
        records[row["authority_key"]] = GeneratorReadinessRecord(
            route=row["authority_key"], readiness=GeneratorReadiness.GOVERNED_BY_ASSET_AUTHORITY,
            reason="output sweep, test only", exit_condition="test only")
        monkeypatch.setattr(readiness, "GENERATOR_READINESS", records)
    elif layer == "manufacturing_output":
        store = _MemoryStore()
        monkeypatch.setattr("app.rmos.runs_v2.store._get_default_store", lambda: store)
        modules = {"app.rmos.manufacturing_output_authority"} | {f.__module__ for f in _gate_functions(row)}
        for name in modules:
            module = importlib.import_module(name)
            if hasattr(module, "compute_feasibility_internal"):
                monkeypatch.setattr(module, "compute_feasibility_internal", _permit)
    elif layer == "other":
        # Keyless RMOS feasibility (WO-0): GREEN in the handler's module and,
        # for a delegate row, in the module the delegate was imported from.
        module = importlib.import_module(row["handler"].rpartition(".")[0])
        delegate = getattr(module, row.get("delegates_to") or "", None)
        for mod in {module, importlib.import_module(getattr(delegate, "__module__", module.__name__))}:
            if hasattr(mod, "compute_feasibility_internal"):
                monkeypatch.setattr(mod, "compute_feasibility_internal", _permit)


# --- programs in a response ------------------------------------------------------

#: A program has at least one line that starts with a G or M word (after an
#: optional N-number). A hash or a file name under a "gcode" key does not.
_PROGRAM_LINE = re.compile(r"(?im)^\s*(N\d+\s*)?[GM]\d")


def _is_line_list(node: Any) -> bool:
    """A non-empty list of single-line strings (retract /apply, /lead_in) is one program."""
    return isinstance(node, list) and bool(node) and all(isinstance(v, str) and "\n" not in v for v in node)


def _json_programs(node: Any, in_gcode: bool = False, where: str = "$") -> List[Tuple[str, str]]:
    """Strings under any key naming gcode (at any depth) that read as programs."""
    found: List[Tuple[str, str]] = []
    if isinstance(node, dict):
        for k, v in node.items():
            if k not in PROSE_KEYS:
                found += _json_programs(v, in_gcode or "gcode" in k.lower(), f"{where}.{k}")
    elif in_gcode and _is_line_list(node):
        found += _json_programs("\n".join(node), True, where)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            found += _json_programs(v, in_gcode, f"{where}[{i}]")
    elif isinstance(node, str) and in_gcode and _PROGRAM_LINE.search(node):
        found.append((where, node))
    return found


def program_texts(content_type: str, body: bytes) -> List[Tuple[str, str]]:
    """(file, text) for every program: the body, JSON *gcode* fields, zip members."""
    ct = content_type.lower()
    if "zip" in ct:
        with zipfile.ZipFile(io.BytesIO(body)) as z:
            return [(n, z.read(n).decode("utf-8", "replace")) for n in z.namelist() if not n.endswith(".json")]
    if "json" in ct:
        return _json_programs(json.loads(body.decode()))
    return [("body", body.decode("utf-8", "replace"))]


# --- issues -----------------------------------------------------------------------

@dataclass(frozen=True)
class Issue:
    case: str
    path: str
    post: str
    mode: str
    file: str
    kind: str  # FAULT | INCONCLUSIVE
    text: str


def _issue(case: Case, file: str, kind: str, text: str) -> Issue:
    return Issue(case.id, case.path, case.post or "-", case.mode or "-", file, kind, text)


def _judge(case: Case, file: str, text: str) -> List[Issue]:
    controller = case.post
    issues = []
    if controller not in MODELLED_CONTROLLERS:
        why = f"no code list modelled for controller {controller}" if controller else "route names no controller"
        issues.append(_issue(case, file, "INCONCLUSIVE", why))
    seen = set()
    for fault in read_program(text, "GRBL" if controller == "GRBL" else "generic").faults:
        plain = re.sub(r"^L\d+ ", "", fault)
        if plain not in seen:
            seen.add(plain)
            issues.append(_issue(case, file, "INCONCLUSIVE" if "INCONCLUSIVE" in plain else "FAULT", plain))
    return issues


def _detail_error(r) -> str:
    try:
        body = r.json()
    except ValueError:
        return ""
    detail = body.get("detail") if isinstance(body, dict) else None
    return detail.get("error", "") if isinstance(detail, dict) else ""


def run_case(client, case: Case) -> List[Issue]:
    if case.request is None:
        return [_issue(case, "-", "INCONCLUSIVE", f"cannot call: {case.why}")]
    # an empty JSON body {} is still a body; only empty params/data/files are dropped
    req = {k: v for k, v in case.request.items() if k == "json" or v}
    r = client.post(case.path, **req)
    if r.status_code >= 500:
        return [_issue(case, "-", "FAULT", f"HTTP {r.status_code}")]
    if r.status_code == 422 and case.mode and _detail_error(r) == "INVALID_MODE":
        return []  # the route refuses this mode: it emits nothing to judge
    if r.status_code >= 300:
        return [_issue(case, "-", "INCONCLUSIVE", f"cannot call: HTTP {r.status_code}")]
    programs = program_texts(r.headers.get("content-type", ""), r.content)
    if not programs:
        return [_issue(case, "-", "INCONCLUSIVE", "response holds no program")]
    return [i for name, text in programs for i in _judge(case, name, text)]


# --- ledger ---------------------------------------------------------------------

@dataclass
class Entry:
    route: str
    kind: str
    match: str
    row: int
    post: str = "*"
    mode: str = "*"
    file: str = "*"
    note: str = ""

    def covers(self, i: Issue) -> bool:
        return (self.route == i.path and self.kind == i.kind
                and fnmatch.fnmatchcase(i.post, self.post) and fnmatch.fnmatchcase(i.mode, self.mode)
                and fnmatch.fnmatchcase(i.file, self.file) and re.search(self.match, i.text) is not None)


def ledger() -> List[Entry]:
    return [Entry(**e) for e in json.loads(LEDGER.read_text(encoding="utf-8"))["entries"]]


def open_item_status() -> Dict[int, str]:
    return {i["id"]: i["status"] for i in json.loads(OPEN_ITEMS.read_text(encoding="utf-8"))["items"]}


def compare(path: str, issues: List[Issue], entries: List[Entry], status: Dict[int, str]) -> List[str]:
    """Red reasons for one route. Empty means the route matches its ledger."""
    mine = [e for e in entries if e.route == path]
    red = [f"entry cites row {e.row}, which is not an open item" for e in mine if e.row not in status]
    for i in issues:
        hits = [e for e in mine if e.covers(i)]
        if not hits:
            red.append(f"UNLISTED {i.kind}: {i.case} [{i.file}] {i.text}")
        elif all(status.get(e.row) == "CLOSED" for e in hits):
            red.append(f"ROW {hits[0].row} IS CLOSED but still: {i.case} [{i.file}] {i.text}")
    for e in mine:
        if status.get(e.row) != "CLOSED" and not any(e.covers(i) for i in issues):
            red.append(f"LISTED BUT GONE: row {e.row} ({e.kind} {e.match!r} post={e.post} mode={e.mode} file={e.file}); close the row, then drop the entry")
    return red


def sweep_route(client, spec: dict, row: dict) -> List[Issue]:
    return [i for case in cases_for(spec, row["path"]) for i in run_case(client, case)]
