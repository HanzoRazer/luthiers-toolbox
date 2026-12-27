"""Live route walk and OpenAPI reconciliation for the manufacturing inventory.

CI-only. Production routers must not import this module.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

_CONVERTER = re.compile(r"\{([^{}:]+):[^{}]+\}")
_SKIP_METHODS = frozenset({"HEAD", "OPTIONS"})
_FRAMEWORK_PATHS = frozenset({
    "/docs",
    "/redoc",
    "/openapi.json",
    "/docs/oauth2-redirect",
})


def normalize_path(path: str) -> str:
    """``{file_path:path}`` and ``{id:int}`` both become ``{name}``."""
    return _CONVERTER.sub(r"{\1}", path or "")


@dataclass(frozen=True)
class LiveRoute:
    method: str
    path: str
    route_name: str
    endpoint: object
    response_model: object
    include_in_schema: bool
    route_type: str
    mount: str = ""  # prefix of the nearest app.mount() above this route; "" = the parent app


@dataclass(frozen=True)
class UnresolvedRoute:
    type_name: str
    prefix: str


@dataclass(frozen=True)
class MountInfo:
    """One ``app.mount()``. ``kind``: api (walked), non_api (known, has no routes), unreadable."""

    prefix: str
    app_type: str
    kind: str
    app: object = None


# Mounted apps known to serve files, not API operations. Anything else that
# exposes no route list is unreadable and is reported, never skipped.
NON_API_MOUNT_APPS = frozenset({"StaticFiles"})


def _is_mount(route, type_name: str) -> bool:
    """A Starlette ``Mount`` (or subclass): it has a path and delegates to another app."""
    if type_name == "Mount":
        return True
    return hasattr(route, "app") and getattr(route, "endpoint", None) is None and not getattr(route, "methods", None) \
        and getattr(route, "path", None) is not None and "WebSocket" not in type_name


def _classify_mount(route, prefix: str) -> MountInfo:
    mounted = getattr(route, "app", None)
    app_type = type(mounted).__name__
    full = prefix + (getattr(route, "path", "") or "")
    if isinstance(getattr(mounted, "routes", None), list):
        return MountInfo(full, app_type, "api", mounted)
    kind = "non_api" if app_type in NON_API_MOUNT_APPS else "unreadable"
    return MountInfo(full, app_type, kind, mounted)


def _methods_of(route, type_name: str) -> set[str]:
    methods = getattr(route, "methods", None)
    if methods:
        return set(methods)
    if "WebSocket" in type_name:
        return {"WEBSOCKET"}
    return set()


def walk_live(routes, prefix: str = "", mount: str = "") -> tuple[list[LiveRoute], list[UnresolvedRoute]]:
    """Descend ``_IncludedRouter`` nodes and ``app.mount()`` sub-apps, carrying the prefix.

    A mount is handled before the leaf case: it has a path but no methods, so
    treating it as a leaf drops every route beneath it without a word. A mount
    whose app exposes no route list is reported as unresolved with its prefix
    and app type, unless it is a known non-API app (see ``walk_mounts``).
    """
    resolved: list[LiveRoute] = []
    unresolved: list[UnresolvedRoute] = []
    for route in routes:
        type_name = type(route).__name__
        if _is_mount(route, type_name):
            info = _classify_mount(route, prefix)
            if info.kind == "api":
                nested, missed = walk_live(info.app.routes, info.prefix, info.prefix)
                resolved.extend(nested)
                unresolved.extend(missed)
            elif info.kind == "unreadable":
                unresolved.append(UnresolvedRoute(f"{type_name}[{info.app_type}]", info.prefix))
            continue
        if type_name == "_IncludedRouter":
            context = getattr(route, "include_context", None)
            original = getattr(route, "original_router", None)
            if original is None:
                unresolved.append(UnresolvedRoute(type_name, prefix))
                continue
            child = prefix + (getattr(context, "prefix", "") or "")
            nested, missed = walk_live(original.routes, child, mount)
            resolved.extend(nested)
            unresolved.extend(missed)
            continue
        path = getattr(route, "path", None)
        if path is None:
            nested_routes = getattr(route, "routes", None)
            if nested_routes:
                nested, missed = walk_live(nested_routes, prefix, mount)
                resolved.extend(nested)
                unresolved.extend(missed)
            else:
                unresolved.append(UnresolvedRoute(type_name, prefix))
            continue
        full = normalize_path(prefix + path)
        endpoint = getattr(route, "endpoint", None)
        model = getattr(route, "response_model", None)
        include = bool(getattr(route, "include_in_schema", True))
        route_name = str(getattr(route, "name", "") or "")
        for method in _methods_of(route, type_name):
            if method in _SKIP_METHODS:
                continue
            resolved.append(LiveRoute(
                method, full, route_name, endpoint, model, include, type_name, mount,
            ))
    return resolved, unresolved


def walk_mounts(routes, prefix: str = "") -> list[MountInfo]:
    """Every ``app.mount()`` in the tree, nested ones included, with its full prefix and kind."""
    found: list[MountInfo] = []
    for route in routes:
        type_name = type(route).__name__
        if _is_mount(route, type_name):
            info = _classify_mount(route, prefix)
            found.append(info)
            if info.kind == "api":
                found.extend(walk_mounts(info.app.routes, info.prefix))
        elif type_name == "_IncludedRouter":
            original = getattr(route, "original_router", None)
            if original is not None:
                context = getattr(route, "include_context", None)
                found.extend(walk_mounts(original.routes, prefix + (getattr(context, "prefix", "") or "")))
        elif getattr(route, "path", None) is None and getattr(route, "routes", None):
            found.extend(walk_mounts(route.routes, prefix))
    return found


def mounted_schemas(routes) -> dict[str, dict]:
    """OpenAPI document of each mounted app that publishes one, keyed by mount prefix."""
    schemas: dict[str, dict] = {}
    for info in walk_mounts(routes):
        build = getattr(info.app, "openapi", None)
        if info.kind == "api" and callable(build) and getattr(info.app, "openapi_url", None):
            schemas[info.prefix] = build()
    return schemas


def naive_walk(routes) -> list[tuple[str, str]]:
    """Direct children only. Nested routers disappear. The negative witness."""
    found: list[tuple[str, str]] = []
    for route in routes:
        path = getattr(route, "path", None)
        if not path:
            continue
        for method in _methods_of(route, type(route).__name__):
            if method in _SKIP_METHODS:
                continue
            found.append((method, normalize_path(path)))
    return found


def openapi_operations(schema: dict) -> set[tuple[str, str]]:
    found: set[tuple[str, str]] = set()
    for path, operations in schema.get("paths", {}).items():
        normalized = normalize_path(path)
        for method in operations:
            verb = method.upper()
            if verb in {"GET", "POST", "PUT", "DELETE", "PATCH"}:
                found.add((verb, normalized))
    return found


def _reconcile_one(live: list[LiveRoute], schema: dict, mount: str) -> list[str]:
    """Routes that belong to one app against that app's own OpenAPI document."""
    documented = {(method, normalize_path(mount + path)) for method, path in openapi_operations(schema)}
    own = [route for route in live if route.mount == mount and route.method != "WEBSOCKET"]
    live_http = {(route.method, route.path) for route in own}
    problems: list[str] = []
    for method, path in sorted(live_http - documented):
        matches = [item for item in own if item.method == method and item.path == path]
        if path[len(mount):] in _FRAMEWORK_PATHS or all(not item.include_in_schema for item in matches):
            continue
        problems.append(f"live-only {method} {path}")
    for method, path in sorted(documented - live_http):
        problems.append(f"openapi-only {method} {path}")
    return problems


def reconcile(live: list[LiveRoute], schema: dict, mounted: dict[str, dict] | None = None) -> list[str]:
    """Return unexpected live/OpenAPI differences. Empty means they reconcile.

    The parent document describes the parent app only, so a route under
    ``app.mount()`` is never expected in it. Each mounted app that publishes a
    document (``mounted``, from ``mounted_schemas``) is checked against its own.
    A mounted app with no document is verified by the route walk alone.
    """
    problems = _reconcile_one(live, schema, "")
    for mount, child_schema in sorted((mounted or {}).items()):
        problems.extend(_reconcile_one(live, child_schema, mount))
    return problems
