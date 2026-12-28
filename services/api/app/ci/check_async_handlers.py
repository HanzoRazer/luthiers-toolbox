"""ST-1: no route handler may block the event loop.

Rule: an ``async def`` route handler must await something real. Awaiting only
an upload read or the request body does not count: such a handler does all its
work on the event loop and should be a plain ``def`` (FastAPI then runs it in a
worker thread). Ratchet: known violations live in a baseline; new ones fail;
a baselined handler that no longer violates fails as stale until removed.

Only an await the handler itself can reach counts. Not counted: an await inside
a nested ``def``/``async def``/``lambda`` (that is another function's body), in
a branch that is dead on a literal constant (``if False:``, ``while 0:``, the
unused arm of ``x if True else y``), or after an unconditional ``return``,
``raise``, ``break`` or ``continue`` in the same block. The analysis is bounded:
it does not evaluate non-literal conditions and does not follow calls.

Limit: this is a floor, not a proof. A reachable await does NOT show a handler
is non-blocking: it may still do blocking work before, after or between
awaits. A handler this check clears has only not been caught by it.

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


_NESTED_SCOPE = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)


def _is_real(node: ast.AST) -> int:
    """1 when this await/async-for/async-with is more than fetching input."""
    text = ast.unparse(node)
    return 0 if any(k in text for k in INPUT_ONLY) else 1


def _const(test: ast.AST) -> Optional[bool]:
    """Truth of a literal constant test; None when it is not a literal."""
    return bool(test.value) if isinstance(test, ast.Constant) else None


def _expr(node: Optional[ast.AST]) -> int:
    """Reachable real awaits in an expression (or any non-statement node)."""
    if node is None or isinstance(node, _NESTED_SCOPE):
        return 0
    if isinstance(node, ast.IfExp):
        known = _const(node.test)
        if known is True:
            return _expr(node.body)
        if known is False:
            return _expr(node.orelse)
    if isinstance(node, ast.BoolOp):
        stop_on = isinstance(node.op, ast.Or)  # `True or x`, `False and x`: x never runs
        n = 0
        for value in node.values:
            n += _expr(value)
            if _const(value) is stop_on:
                break
        return n
    own = _is_real(node) if isinstance(node, ast.Await) else 0
    return own + sum(_expr(child) for child in ast.iter_child_nodes(node))


def _block(stmts: List[ast.stmt]) -> Tuple[int, bool]:
    """(reachable real awaits, whether the block always exits before its end)."""
    n = 0
    for stmt in stmts:
        count, exits = _stmt(stmt)
        n += count
        if exits:
            return n, True  # the rest of this block cannot run
    return n, False


def _exit_stmt(node: ast.stmt) -> Tuple[int, bool]:
    """return / raise / break / continue: nothing after it in the block runs."""
    return sum(_expr(c) for c in ast.iter_child_nodes(node)), True


def _if_stmt(node: ast.If) -> Tuple[int, bool]:
    known = _const(node.test)
    n = _expr(node.test)
    if known is not None:  # literal test: only one arm can run
        count, exits = _block(node.body if known else node.orelse)
        return n + count, exits
    body_n, body_exits = _block(node.body)
    else_n, else_exits = _block(node.orelse)
    return n + body_n + else_n, body_exits and else_exits


def _while_stmt(node: ast.While) -> Tuple[int, bool]:
    n = _expr(node.test)
    if _const(node.test) is not False:
        n += _block(node.body)[0]
    return n + _block(node.orelse)[0], False


def _for_stmt(node: ast.stmt) -> Tuple[int, bool]:
    n = _is_real(node) if isinstance(node, ast.AsyncFor) else 0
    n += _expr(node.target) + _expr(node.iter)
    return n + _block(node.body)[0] + _block(node.orelse)[0], False


def _with_stmt(node: ast.stmt) -> Tuple[int, bool]:
    # A context manager may swallow a raise, so the block is not treated as an exit.
    n = _is_real(node) if isinstance(node, ast.AsyncWith) else 0
    n += sum(_expr(item) for item in node.items)
    return n + _block(node.body)[0], False


def _try_stmt(node: ast.stmt) -> Tuple[int, bool]:
    n, body_exits = _block(node.body)
    else_exits = False
    if not body_exits:  # the else clause runs only when the body falls off its end
        else_n, else_exits = _block(node.orelse)
        n += else_n
    handlers_exit = True
    for handler in node.handlers:
        h_n, h_exits = _block(handler.body)
        n += _expr(handler.type) + h_n
        handlers_exit = handlers_exit and h_exits
    final_n, final_exits = _block(node.finalbody)
    return n + final_n, final_exits or ((body_exits or else_exits) and handlers_exit)


def _match_stmt(node: ast.Match) -> Tuple[int, bool]:
    n = _expr(node.subject)
    for case in node.cases:
        n += _expr(case.guard) + _block(case.body)[0]
    return n, False


_STMT = {
    ast.Return: _exit_stmt, ast.Raise: _exit_stmt, ast.Break: _exit_stmt, ast.Continue: _exit_stmt,
    ast.If: _if_stmt, ast.While: _while_stmt,
    ast.For: _for_stmt, ast.AsyncFor: _for_stmt,
    ast.With: _with_stmt, ast.AsyncWith: _with_stmt,
    ast.Try: _try_stmt, ast.Match: _match_stmt,
}
if hasattr(ast, "TryStar"):
    _STMT[ast.TryStar] = _try_stmt


def _stmt(node: ast.stmt) -> Tuple[int, bool]:
    if isinstance(node, _NESTED_SCOPE):
        return 0, False
    handler = _STMT.get(type(node))
    if handler:
        return handler(node)
    return sum(_expr(c) for c in ast.iter_child_nodes(node)), False


def _real_awaits(fn) -> int:
    """Real awaits the handler's own body can reach. See the module docstring for the limits."""
    try:
        tree = ast.parse(textwrap.dedent(inspect.getsource(fn)))
    except (OSError, TypeError, SyntaxError) as exc:  # uncheckable is not a pass
        raise RuntimeError(f"cannot read source of {fn.__module__}.{fn.__qualname__}: {exc}") from exc
    if len(tree.body) != 1 or not isinstance(tree.body[0], (ast.FunctionDef, ast.AsyncFunctionDef)):
        raise RuntimeError(f"source of {fn.__module__}.{fn.__qualname__} is not a single function definition")
    return _block(tree.body[0].body)[0]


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
