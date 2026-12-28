#!/usr/bin/env python3
"""
F052: find router modules that serve no live route.

A file under ``services/api/app`` that declares routes but contributes no
endpoint to the running app is either dead, superseded, or a feature nobody
connected. Until this check, nothing in CI could tell: the manifest-discipline
ratchet checks manifest membership and absorbs such files in its allowlist and
baseline, and the wiring gate looked only at manifest routers.

    router files   = app/**.py that declare a route  (check_manifest_discipline.find_router_files)
    live modules   = __module__ of every endpoint in the mounted app  (walk_live)
    unmounted      = router files whose module serves no live endpoint

Every unmounted module must be listed in ``unmounted_router_exceptions.json``
with a class, reason, owner and revisit trigger. A module that is unmounted and
not listed fails. A listed module that is now live, or no longer exists, fails
as stale. Nothing is mounted, removed or retired by this check.

Limits, by design: ownership is per module, so a module with one mounted router
and a second router nobody included counts as mounted. The router-file walk is
static, so routes registered without a decorator or ``add_api_route`` call in
the file are not seen as router files.

Usage (from services/api):
    python ../../scripts/ci/check_unmounted_routers.py
"""
from __future__ import annotations

import functools
import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Set

REPO_ROOT = Path(__file__).resolve().parents[2]
API_ROOT = REPO_ROOT / "services" / "api"
EXCEPTIONS_PATH = Path(__file__).resolve().parent / "unmounted_router_exceptions.json"
# An env switch named by an exception must be one the app really reads here.
SWITCH_SOURCE = API_ROOT / "app" / "main.py"

CLASSES = frozenset({"superseded_duplicate", "disconnected_feature", "intentional"})
REQUIRED_FIELDS = ("module", "class", "reason", "owner", "revisit_trigger")
_TRUTHY = frozenset({"1", "true", "yes"})


@dataclass
class Outcome:
    router_files: int = 0
    live_modules: int = 0
    unexpected: List[str] = field(default_factory=list)   # unmounted, not listed
    stale: List[str] = field(default_factory=list)        # listed, but live or gone
    accepted: List[str] = field(default_factory=list)     # unmounted and listed
    env_mounted: List[str] = field(default_factory=list)  # listed, live only because its switch is on
    by_class: Dict[str, int] = field(default_factory=dict)

    @property
    def passed(self) -> bool:
        return not self.unexpected and not self.stale


def _ensure_paths() -> None:
    for path in (API_ROOT, API_ROOT / "scripts"):
        if str(path) not in sys.path:
            sys.path.insert(0, str(path))


def relpath_to_module(relpath: str) -> str:
    """``routers/x`` -> ``app.routers.x``; a package ``__init__`` maps to the package."""
    parts = relpath.split("/")
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(["app", *parts])


def router_modules() -> Set[str]:
    """Dotted names of every app module that declares a route (the existing file walk)."""
    _ensure_paths()
    import check_manifest_discipline as discipline

    return {relpath_to_module(rel) for rel in discipline.find_router_files()}


def _unwrap(fn: Any) -> Any:
    """The function behind decorators and ``functools.partial``, whose own module is ``functools``."""
    for _ in range(10):
        if hasattr(fn, "__wrapped__"):
            fn = fn.__wrapped__
        elif isinstance(fn, functools.partial):
            fn = fn.func
        else:
            break
    return fn


def live_endpoint_modules(app: Any) -> Set[str]:
    """Modules that own at least one endpoint in the mounted app, through nested routers."""
    _ensure_paths()
    from app.ci.manufacturing_output_walk import walk_live

    live, unresolved = walk_live(app.routes)
    if unresolved:
        raise RuntimeError(f"route walk could not descend {len(unresolved)} node(s): {unresolved[:3]}")
    modules = {
        module
        for module in (getattr(_unwrap(r.endpoint), "__module__", None) for r in live if r.endpoint is not None)
        if module
    }
    if not modules:
        raise RuntimeError("route walk found 0 endpoints: every router would look unmounted")
    return modules


def load_exceptions(path: Path = EXCEPTIONS_PATH) -> List[Dict[str, str]]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    entries = data["exceptions"]
    seen: Set[str] = set()
    for entry in entries:
        missing = [key for key in REQUIRED_FIELDS if not str(entry.get(key, "")).strip()]
        if missing:
            raise ValueError(f"exception entry {entry.get('module')!r} lacks {missing}")
        if entry["class"] not in CLASSES:
            raise ValueError(f"exception entry {entry['module']!r} has unknown class {entry['class']!r}")
        if entry["module"] in seen:
            raise ValueError(f"exception entry {entry['module']!r} is listed twice")
        seen.add(entry["module"])
    return entries


def _env_mounts(entry: Dict[str, str]) -> bool:
    """True when the entry's module is mounted only under an env switch that is on now."""
    name = entry.get("mounted_when_env")
    return bool(name) and os.getenv(name, "").lower() in _TRUTHY


def unknown_switches(exceptions: List[Dict[str, str]], source: Path | None = None) -> List[str]:
    """Entries whose ``mounted_when_env`` names a variable the app's entry point never reads."""
    text = Path(source or SWITCH_SOURCE).read_text(encoding="utf-8")
    return [
        f"{entry['module']}: mounted_when_env {entry['mounted_when_env']!r} is not read in {Path(source or SWITCH_SOURCE).name}"
        for entry in exceptions
        if entry.get("mounted_when_env") and f'"{entry["mounted_when_env"]}"' not in text
    ]


def evaluate(routers: Iterable[str], live: Iterable[str], exceptions: List[Dict[str, str]]) -> Outcome:
    routers, live = set(routers), set(live)
    listed = {entry["module"]: entry for entry in exceptions}
    unmounted = routers - live
    out = Outcome(router_files=len(routers), live_modules=len(live))
    out.unexpected = sorted(unmounted - set(listed))
    for module, entry in sorted(listed.items()):
        if module not in routers:
            out.stale.append(f"{module}: listed, but no such router module exists now")
        elif module in live:
            if _env_mounts(entry):
                out.env_mounted.append(module)
            else:
                out.stale.append(f"{module}: listed, but it now serves live routes")
        else:
            out.accepted.append(module)
            out.by_class[entry["class"]] = out.by_class.get(entry["class"], 0) + 1
    return out


def check(app: Any, exceptions_path: Path = EXCEPTIONS_PATH) -> Outcome:
    exceptions = load_exceptions(exceptions_path)
    out = evaluate(router_modules(), live_endpoint_modules(app), exceptions)
    out.stale += unknown_switches(exceptions)
    return out


def describe(out: Outcome) -> List[str]:
    lines = [f"UNMOUNTED, NOT LISTED: {m} (mount it, or add an entry to {EXCEPTIONS_PATH.name})" for m in out.unexpected]
    lines += [f"STALE EXCEPTION: {s} (remove the entry)" for s in out.stale]
    return lines


def summary(out: Outcome) -> str:
    classes = ", ".join(f"{n} {name}" for name, n in sorted(out.by_class.items())) or "none"
    text = (
        f"{out.router_files} router modules, {out.live_modules} modules serve live routes; "
        f"{len(out.accepted)} unmounted and listed ({classes}); "
        f"{len(out.unexpected)} unmounted and not listed; {len(out.stale)} stale"
    )
    if out.env_mounted:
        text += f"; {len(out.env_mounted)} listed and mounted by its env switch"
    return text


def main() -> int:
    _ensure_paths()
    os.chdir(API_ROOT)
    try:
        from app.main import app

        out = check(app)
    except Exception as exc:  # startup or check failure: a check that cannot run has not passed
        print(f"FAIL: unmounted-router check could not run: {type(exc).__name__}: {exc}")
        return 2
    print(summary(out))
    for line in describe(out):
        print(line)
    print("OK" if out.passed else "FAIL")
    return 0 if out.passed else 1


if __name__ == "__main__":
    sys.exit(main())
