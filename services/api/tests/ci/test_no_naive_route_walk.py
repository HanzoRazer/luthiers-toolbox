"""F001: CI tooling must not read the route table with a plain loop.

On FastAPI 0.137 an included router is kept as a wrapper object, so
``for r in app.routes`` sees the top-level objects only (155 wrappers; 6 or 10
after the usual type filter) while the app serves 1,157 routes. Three CI
scripts did this and passed while checking almost nothing. The route table is
read through ``app.ci.manufacturing_output_walk.walk_live`` (or FastAPI's
``iter_route_contexts``); any other use of ``app.routes`` in CI tooling fails
here unless it is listed in ``KNOWN`` with its reason.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]
SCAN_DIRS = ("services/api/app/ci", "scripts", "services/api/scripts")
APP_NAMES = frozenset({"app", "fastapi_app", "application"})
WALKERS = frozenset({"walk_live", "walk_mounts", "mounted_schemas", "iter_route_contexts"})

# path -> why its use of the raw route table is accepted. An entry whose file
# no longer uses the raw table fails as stale.
KNOWN = {
    "services/api/app/ci/manufacturing_output_inventory.py":
        "hands app.routes to walk_live-based helpers, and to naive_walk as its negative witness",
    "scripts/audit/rmos_authority_map.py":
        "has its own recursive walker over included routers; reports the top-level count as a label",
    "scripts/generate_api_contract.py":
        "NOT REPAIRED: plain loop, not run in CI. Outside F001's three files (see TH-02)",
    "scripts/governance/check_routing_truth.py":
        "NOT REPAIRED: plain loop over app.router.routes, warning-only in CI. Outside F001's three files (see TH-02)",
}


def _is_route_table(node: ast.AST) -> bool:
    """``app.routes`` or ``app.router.routes``."""
    if not (isinstance(node, ast.Attribute) and node.attr == "routes"):
        return False
    base = node.value
    if isinstance(base, ast.Attribute) and base.attr == "router":
        base = base.value
    return isinstance(base, ast.Name) and base.id in APP_NAMES


def _call_name(call: ast.Call) -> str:
    fn = call.func
    return fn.id if isinstance(fn, ast.Name) else getattr(fn, "attr", "")


def naive_uses(source: str) -> list[int]:
    """Line numbers where the raw route table is used other than as a walker argument."""
    tree = ast.parse(source)
    allowed: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _call_name(node) in WALKERS:
            allowed.update(id(arg) for arg in node.args if _is_route_table(arg))
    return sorted(
        node.lineno for node in ast.walk(tree)
        if _is_route_table(node) and id(node) not in allowed
    )


def scan_repo() -> dict[str, list[int]]:
    found: dict[str, list[int]] = {}
    scanned = 0
    for rel in SCAN_DIRS:
        root = REPO_ROOT / rel
        assert root.is_dir(), f"scan directory missing: {root}"
        for path in sorted(root.rglob("*.py")):
            if "__pycache__" in path.parts or "node_modules" in path.parts:
                continue
            scanned += 1
            lines = naive_uses(path.read_text(encoding="utf-8", errors="replace"))
            if lines:
                found[path.relative_to(REPO_ROOT).as_posix()] = lines
    assert scanned > 50, f"scanned only {scanned} files: the scan is not seeing the tree"
    return found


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
    found = scan_repo()
    stale = sorted(path for path in KNOWN if path not in found)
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
