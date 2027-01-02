"""F001: CI tooling must not read the route table with a plain loop.

On FastAPI 0.137 an included router is kept as a wrapper object, so
``for r in app.routes`` sees the top-level objects only (155 wrappers; 6 or 10
after the usual type filter) while the app serves 1,157 routes. Three CI
scripts did this and passed while checking almost nothing. The route table is
read through ``app.ci.manufacturing_output_walk.walk_live`` (or FastAPI's
``iter_route_contexts``); any other use of ``app.routes`` fails here unless it
is listed in ``KNOWN`` with its reason.

TH-02 widened the scan from CI tooling to all of ``services/api/app`` and
``services/api/tests``, and the detector now also sees ``client.app.routes``
and ``request.app.routes``. It is syntactic: it sees ``<app>.routes`` and
``<app>.router.routes`` where ``<app>`` is named app, fastapi_app or
application; a route table reached under any other name is not seen.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]
SCAN_DIRS = ("services/api/app", "services/api/tests", "scripts", "services/api/scripts")
APP_NAMES = frozenset({"app", "fastapi_app", "application"})
# walk_routes: tests/_manufacturing_output_testkit.py, a thin wrapper over walk_live.
WALKERS = frozenset({"walk_live", "walk_mounts", "mounted_schemas", "iter_route_contexts", "walk_routes"})

# path -> why its use of the raw route table is accepted. An entry whose file
# no longer uses the raw table fails as stale. Since TH-02 the scan covers all
# of services/api/app and services/api/tests as well as the CI scripts.
KNOWN = {
    "services/api/app/ci/manufacturing_output_inventory.py":
        "hands app.routes to walk_live-based helpers, and to naive_walk as its negative witness",
    "scripts/audit/rmos_authority_map.py":
        "has its own recursive walker over included routers; reports the top-level count as a label",
    "services/api/app/main.py":
        "fallbacks, PR-09: re-adds routing-truth, health and saw-batch routes it cannot see (ledger row 164)",
    "services/api/tests/rmos/test_rmos_governed_cam_path.py":
        "plain loop never finds the adaptive plan route, so 3 tests always skip (ledger row 165)",
    "services/api/tests/ci/test_route_walkers_see_nested_routes.py":
        "deliberate negative witness (_old_loop_paths) and a fixture check that finds a real Mount without the walker",
    "services/api/tests/rmos/test_manufacturing_authority_discovery.py":
        "deliberate negative witness: the naive list must be shorter than the walked one",
    "services/api/tests/ci/test_wo_route_truth_1.py":
        "appends an unreadable wrapper to a test app as a fail proof; reads nothing",
    "services/api/tests/test_cf4_flying_v_toolpath_containment.py":
        "_toolpath_posts wraps walk_routes (walk_live)",
    "services/api/tests/test_p2_neck_gcode_proof.py":
        "neck_program_routes wraps walk_routes (walk_live)",
    "services/api/tests/test_headstock_endpoint_evidence_correction_002a.py":
        "own recursive _walk over _IncludedRouter wrappers",
    "services/api/tests/test_p2_neck_gcode_generator_containment.py":
        "own recursive _walk over _IncludedRouter wrappers",
}


def _is_route_table(node: ast.AST) -> bool:
    """``app.routes`` or ``app.router.routes``, also as an attribute (``client.app.routes``)."""
    if not (isinstance(node, ast.Attribute) and node.attr == "routes"):
        return False
    base = node.value
    if isinstance(base, ast.Attribute) and base.attr == "router":
        base = base.value
    if isinstance(base, ast.Name):
        return base.id in APP_NAMES
    return isinstance(base, ast.Attribute) and base.attr in APP_NAMES


def _call_name(call: ast.Call) -> str:
    fn = call.func
    return fn.id if isinstance(fn, ast.Name) else getattr(fn, "attr", "")


def naive_uses(source: str, tree: ast.AST | None = None) -> list[int]:
    """Line numbers where the raw route table is used other than as a walker argument."""
    tree = ast.parse(source) if tree is None else tree
    allowed: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _call_name(node) in WALKERS:
            allowed.update(id(arg) for arg in node.args if _is_route_table(arg))
    return sorted(
        node.lineno for node in ast.walk(tree)
        if _is_route_table(node) and id(node) not in allowed
    )


# An attribute named ``routes`` cannot occur without this text, so a file that
# lacks it cannot hold a hit and is not parsed.
_MAY_HIT = re.compile(r"\.\s*routes\b")


def _hits(source: str) -> list[int]:
    if not _MAY_HIT.search(source):
        return []
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    return naive_uses(source, tree)


def scan_repo(overrides: dict[str, str] | None = None) -> dict[str, list[int]]:
    """Repo-relative path -> lines with a raw route-table use.

    ``overrides`` maps a repo-relative path to source text read instead of the
    file, for fail proofs. A file that does not parse is skipped here; the
    unparseable-file list (ledger row 154) owns those.
    """
    overrides = overrides or {}
    found: dict[str, list[int]] = {}
    scanned = 0
    seen: set[str] = set()
    for rel in SCAN_DIRS:
        root = REPO_ROOT / rel
        assert root.is_dir(), f"scan directory missing: {root}"
        for path in sorted(root.rglob("*.py")):
            if "__pycache__" in path.parts or "node_modules" in path.parts:
                continue
            key = path.relative_to(REPO_ROOT).as_posix()
            if key in seen:
                continue
            seen.add(key)
            source = overrides.get(key)
            if source is None:
                source = path.read_text(encoding="utf-8", errors="replace")
            scanned += 1
            lines = _hits(source)
            if lines:
                found[key] = lines
    assert scanned > 2000, f"scanned only {scanned} files: the scan is not seeing the tree"
    return found


def stale_known(found: dict[str, list[int]]) -> list[str]:
    """KNOWN entries whose file no longer uses the raw route table."""
    return sorted(path for path in KNOWN if path not in found)


# The three loops F001 named, as they stood on main c036c2e0.
OLD_ENDPOINT_GOVERNANCE = "routes = [r for r in app.routes if isinstance(r, APIRoute)]\n"
OLD_VERIFY_API_WIRING = "route_count = len([r for r in app.routes if hasattr(r, 'methods')])\n"
OLD_DUMP_AND_ASSERT = "for r in app.routes:\n    path = getattr(r, 'path', None)\n"


@pytest.mark.parametrize("old", [OLD_ENDPOINT_GOVERNANCE, OLD_VERIFY_API_WIRING, OLD_DUMP_AND_ASSERT])
def test_detector_catches_the_three_old_loops(old):
    assert naive_uses(old) == [1]


@pytest.mark.parametrize("source", [
    "x = list(app.routes)\n",
    "n = len(app.router.routes)\n",
    "for r in fastapi_app.routes:\n    pass\n",
    "helper(app.routes)\n",
])
def test_detector_catches_other_raw_uses(source):
    assert naive_uses(source) == [1]


@pytest.mark.parametrize("source", [
    "live, unresolved = walk_live(app.routes)\n",
    "for ctx in iter_route_contexts(app.routes):\n    pass\n",
    "nested = walk_live(original.routes, child)\n",
    "text = 'the live app.routes table'\n",
])
def test_detector_accepts_walker_use(source):
    assert naive_uses(source) == []


def test_ci_tooling_reads_routes_through_the_walker():
    found = scan_repo()
    walker = "services/api/app/ci/manufacturing_output_walk.py"
    unexpected = {path: lines for path, lines in found.items() if path not in KNOWN and path != walker}
    assert not unexpected, (
        f"raw app.routes use in CI tooling: {unexpected}. "
        "Use app.ci.manufacturing_output_walk.walk_live; a plain loop misses nested routers (F001)."
    )


def test_known_list_is_not_stale():
    stale = stale_known(scan_repo())
    assert not stale, f"KNOWN entries no longer use the raw route table; remove them: {stale}"


def test_the_three_f001_files_are_clean():
    found = scan_repo()
    for path in (
        "services/api/app/ci/check_endpoint_governance.py",
        "scripts/ci/verify_api_wiring.py",
        "services/api/scripts/dump_and_assert_routes.py",
    ):
        assert (REPO_ROOT / path).is_file(), path
        assert path not in found, f"{path} still reads app.routes directly at lines {found[path]}"
