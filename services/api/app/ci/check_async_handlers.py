"""ST-1: no route handler may block the event loop.

Rule: an ``async def`` route handler must await something real. Awaiting only
an upload read or the request body does not count: such a handler does all its
work on the event loop and should be a plain ``def`` (FastAPI then runs it in a
worker thread). Ratchet: known violations live in a baseline; new ones fail;
a baselined handler that no longer violates fails as stale until removed.

    cd services/api
    python -m app.ci.check_async_handlers --baseline app/ci/async_handlers_baseline.json
    python -m app.ci.check_async_handlers --write-baseline app/ci/async_handlers_baseline.json

Exit codes: 0 = no new and no stale entries; 2 = new or stale entries, or the
check could not run (no routes found, a handler whose source cannot be read).
CI-only. Production routers must not import this module.
"""
from __future__ import annotations

import argparse
import ast
import inspect
import json
import sys
import textwrap
from pathlib import Path
from typing import List, Optional, Set, Tuple

from app.ci.manufacturing_output_walk import walk_live

# Awaits that only fetch input: they do not make a handler's work asynchronous.
INPUT_ONLY = (".read(", ".json(", ".body(", ".form(")


def _unwrap(fn):
    for _ in range(10):
        if not hasattr(fn, "__wrapped__"):
            break
        fn = fn.__wrapped__
    return fn


def _real_awaits(fn) -> int:
    try:
        tree = ast.parse(textwrap.dedent(inspect.getsource(fn)))
    except (OSError, TypeError, SyntaxError) as exc:  # uncheckable is not a pass
        raise RuntimeError(f"cannot read source of {fn.__module__}.{fn.__qualname__}: {exc}") from exc
    n = 0
    for node in ast.walk(tree):
        if isinstance(node, (ast.Await, ast.AsyncFor, ast.AsyncWith)):
            text = ast.unparse(node)
            if not any(k in text for k in INPUT_ONLY):
                n += 1
    return n


def survey(app) -> Tuple[Set[str], int]:
    """(handlers that never yield, number of route handlers examined)."""
    live, unresolved = walk_live(app.routes)
    if unresolved:
        raise RuntimeError(f"route walk could not descend {len(unresolved)} node(s): {unresolved[:3]}")
    out: Set[str] = set()
    examined = 0
    for route in live:
        if route.endpoint is None:
            continue
        examined += 1
        fn = _unwrap(route.endpoint)
        if inspect.iscoroutinefunction(fn) and _real_awaits(fn) == 0:
            out.add(f"{fn.__module__}:{fn.__qualname__}")
    if examined == 0:
        raise RuntimeError("route walk found 0 handlers: nothing was checked")
    return out, examined


def violations(app) -> Set[str]:
    return survey(app)[0]


def compare(found: Set[str], base: Set[str]) -> Tuple[List[str], List[str]]:
    """(new, stale)."""
    return sorted(found - base), sorted(base - found)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--baseline")
    ap.add_argument("--write-baseline")
    a = ap.parse_args(argv)
    from app.main import app

    try:
        found, examined = survey(app)
    except RuntimeError as exc:
        print(f"FAIL: {exc}")
        return 2
    print(f"route handlers examined: {examined}")
    print(f"async handlers that never yield: {len(found)}")
    if a.write_baseline:
        text = json.dumps(sorted(found), indent=1) + "\n"
        Path(a.write_baseline).write_text(text, encoding="utf-8", newline="\n")
        return 0
    base: Set[str] = set(json.loads(Path(a.baseline).read_text(encoding="utf-8"))) if a.baseline else set()
    new, stale = compare(found, base)
    for k in new:
        print(f"NEW    {k}  -> make it def, or await real async work")
    for k in stale:
        print(f"STALE  {k}  -> fixed or removed: delete it from the baseline")
    if new or stale:
        return 2
    print(f"OK: no new or stale entries against {len(base)} baselined")
    return 0


if __name__ == "__main__":
    sys.exit(main())
