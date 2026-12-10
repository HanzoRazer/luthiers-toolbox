"""One-hop program helpers for the manufacturing-output inventory (WO-0).

A handler that writes G-code through a plain function is found by the
function's content (writes_program), not by its name. Source and route
metadata only; does not call generators.
"""
from __future__ import annotations

import inspect

from app.ci.manufacturing_output_ast import (
    Facts,
    call_name,
    facts_of,
    function_node,
    handler_source,
    iter_calls,
    unwrap,
    writes_program,
)


def _lookup(endpoint, name: str):
    module = inspect.getmodule(unwrap(endpoint))
    if module is None:
        return None
    value = getattr(module, name, None)
    if inspect.isfunction(value) or inspect.iscoroutinefunction(value):
        return value
    return None


def program_helpers(endpoint, fn) -> list[tuple[int, str]]:
    """Plain functions, one hop from the handler, whose content writes a program.

    The callee is resolved in the handler's module namespace (defined there or
    imported into it) and judged by content (writes_program), not by its name.
    Methods and builtins do not resolve and are not followed.
    """
    if fn is None:
        return []
    found: list[tuple[int, str]] = []
    seen: set[str] = set()
    for call in iter_calls(fn):
        name = call_name(call)
        if not name or name in seen:
            continue
        seen.add(name)
        helper = _lookup(endpoint, name)
        if helper is None or unwrap(helper) is unwrap(endpoint):
            continue
        helper_fn = function_node(handler_source(helper), getattr(unwrap(helper), "__name__", None))
        if writes_program(helper_fn):
            found.append((call.lineno, name))
    return found


def handler_facts(endpoint, fn, source: str) -> Facts:
    """facts_of, plus content-proven program helpers as delegate edges.

    Only when the handler shows no program call and no known delegate. A
    helper becomes a delegate, so _apply_delegate composes the caller's and
    the helper's own authority instead of reading the helper as ungoverned.
    """
    facts = facts_of(fn, source)
    if not facts.emits and not facts.delegates:
        facts.delegates.extend(program_helpers(endpoint, fn))
    return facts
