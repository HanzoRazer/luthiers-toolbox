#!/usr/bin/env python3
"""
Route Conflict Detector

Reads the live route table of the real app and reports every method+path that
more than one handler serves. Run as a CI gate to prevent route shadowing.

TH-02: this script used to parse router_registry/manifest.py, which holds no
specs since they moved to manifests/*.py. It scanned 0 routers, found 0 routes
and passed. It now imports the app and walks its table with
``app.ci.manufacturing_output_walk``; a table that fails non-vacuity (empty, an
unreadable node, or disagreeing with OpenAPI) fails the gate.

Parameter names do not distinguish paths: ``/a/{id}`` and ``/a/{name}`` are the
same route. Keys are ``METHOD /path``. A baseline entry that no longer
conflicts fails the gate, so the baseline cannot go stale.

Usage:
    python scripts/ci/check_route_conflicts.py
    python scripts/ci/check_route_conflicts.py --verbose
    python scripts/ci/check_route_conflicts.py --write-baseline
"""
from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
API_ROOT = REPO_ROOT / "services" / "api"
BASELINE_PATH = API_ROOT / "app" / "ci" / "route_conflicts_baseline.json"

if str(API_ROOT) not in sys.path:
    sys.path.insert(0, str(API_ROOT))

from app.ci.manufacturing_output_walk import BlindRouteTable, assert_not_blind, walk_live  # noqa: E402


def load_baseline() -> set[str]:
    """Allowed conflicts. A missing or unreadable file is an error, not an empty baseline."""
    data = json.loads(BASELINE_PATH.read_text(encoding="utf-8"))
    return set(data["allowed_conflicts"])


def save_baseline(conflicts: dict) -> None:
    data = {
        "description": "Known route conflicts (existing debt). Each entry must still conflict; see ledger row 164.",
        "allowed_conflicts": sorted(conflicts),
    }
    BASELINE_PATH.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print(f"Baseline written to {BASELINE_PATH}")


def normalize_path(path: str) -> str:
    """Strip a trailing slash, collapse '//', and drop parameter names."""
    path = path.rstrip("/")
    if not path.startswith("/"):
        path = "/" + path
    while "//" in path:
        path = path.replace("//", "/")
    return re.sub(r"\{[^}]+\}", "{param}", path)


def find_conflicts(live) -> dict[str, list]:
    """``METHOD /path`` -> the live routes serving it, in registration order, when there are 2+."""
    by_key: dict[str, list] = defaultdict(list)
    for route in live:
        by_key[f"{route.method} {normalize_path(route.path)}"].append(route)
    return {key: routes for key, routes in by_key.items() if len(routes) > 1}


@dataclass
class ConflictReport:
    route_count: int
    conflicts: dict[str, list]
    baseline: set[str]
    new: list[str] = field(default_factory=list)
    stale: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not self.new and not self.stale


def check_live(app=None, walk=walk_live, baseline: set[str] | None = None) -> ConflictReport:
    """Conflicts in the live table against the baseline. Raises ``BlindRouteTable``."""
    if app is None:
        from app.main import app as real_app
        app = real_app
    live = assert_not_blind(app, walk=walk)
    conflicts = find_conflicts(live)
    allowed = load_baseline() if baseline is None else set(baseline)
    return ConflictReport(
        route_count=len(live),
        conflicts=conflicts,
        baseline=allowed,
        new=sorted(key for key in conflicts if key not in allowed),
        stale=sorted(key for key in allowed if key not in conflicts),
    )


def _handler(route) -> str:
    endpoint = route.endpoint
    module = getattr(endpoint, "__module__", "?")
    name = getattr(endpoint, "__qualname__", getattr(endpoint, "__name__", "?"))
    return f"{module}.{name}"


def describe(key: str, routes: list) -> list[str]:
    same = all(route.endpoint is routes[0].endpoint for route in routes)
    kind = "the same function registered twice" if same else "different handlers"
    lines = [f"CONFLICT: {key}  ({len(routes)} registrations, {kind})"]
    for index, route in enumerate(routes, 1):
        note = "  <- answers (registered first)" if index == 1 else ""
        lines.append(f"  {index}. {_handler(route)}{note}")
    return lines


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    verbose = "--verbose" in argv or "-v" in argv
    print("=" * 60)
    print("Route Conflict Detector (live route table)")
    print("=" * 60)
    try:
        report = check_live(baseline=set() if "--write-baseline" in argv else None)
    except BlindRouteTable as exc:
        print(f"[FAIL] {exc}")
        return 1
    print(f"Walked {report.route_count} routes; {len(report.conflicts)} method+path served more than once")
    print()
    if "--write-baseline" in argv:
        save_baseline(report.conflicts)
        return 0
    for key in report.new:
        print("\n".join(describe(key, report.conflicts[key])))
        print()
    if verbose:
        for key in sorted(set(report.conflicts) - set(report.new)):
            print("[baselined] " + "\n".join(describe(key, report.conflicts[key])))
    for key in report.stale:
        print(f"STALE BASELINE: {key} no longer conflicts; remove it from {BASELINE_PATH.name}")
    known = len(report.conflicts) - len(report.new)
    if report.passed:
        print(f"[PASS] {known} known conflicts (baselined), 0 new, among {report.route_count} routes")
        return 0
    print(f"[FAIL] {len(report.new)} new conflict(s), {len(report.stale)} stale baseline entr(ies), "
          f"{known} known, among {report.route_count} routes")
    print("To fix: give one of the conflicting routes a unique path, or remove a stale baseline entry")
    return 1


if __name__ == "__main__":
    sys.exit(main())
