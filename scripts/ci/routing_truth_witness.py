#!/usr/bin/env python3
"""Routing-truth route witness for .github/workflows/routing_truth.yml (TH-02).

Replaces the workflow's inline Python, which listed ``app.routes`` with a plain
loop and saw 6 of 1,157 routes on FastAPI 0.137. Writes the same witness text:

    status=MOUNTED | NOT_MOUNTED | IMPORT_ERROR | BLIND
    expected=/api/_meta/routing-truth
    routing_or_meta_routes: (one "- path" line each)
    total_routes=<n>

BLIND means the route table failed non-vacuity (empty, an unreadable node, or
disagreeing with OpenAPI). The workflow's mounted-route step accepts only
MOUNTED, so BLIND fails it, as IMPORT_ERROR and NOT_MOUNTED do.

Usage (from services/api, as the workflow runs it):
    python ../../scripts/ci/routing_truth_witness.py
"""
from __future__ import annotations

import os
import sys
import traceback
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
API_ROOT = REPO_ROOT / "services" / "api"
EXPECTED = "/api/_meta/routing-truth"

if str(API_ROOT) not in sys.path:
    sys.path.insert(0, str(API_ROOT))


def witness_lines(app=None, walk=None) -> list[str]:
    try:
        from app.ci.manufacturing_output_walk import BlindRouteTable, assert_not_blind, walk_live

        if app is None:
            from app.main import app as real_app
            app = real_app
    except Exception:
        return ["status=IMPORT_ERROR", f"expected={EXPECTED}", "traceback:", traceback.format_exc()]
    try:
        live = assert_not_blind(app, walk=walk or walk_live)
    except BlindRouteTable as exc:
        return ["status=BLIND", f"expected={EXPECTED}", f"reason={exc}"]
    paths = sorted({route.path for route in live})
    meta_routes = [path for path in paths if "routing" in path or path.startswith("/api/_meta")]
    status = "MOUNTED" if EXPECTED in paths else "NOT_MOUNTED"
    return [
        f"status={status}",
        f"expected={EXPECTED}",
        "routing_or_meta_routes:",
        *[f"- {path}" for path in meta_routes],
        f"total_routes={len(live)}",
    ]


def main() -> int:
    workspace = Path(os.environ.get("GITHUB_WORKSPACE") or REPO_ROOT)
    text = "\n".join(witness_lines()) + "\n"
    (workspace / "routing_truth_route_witness.txt").write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
