"""
Governance Router (Consolidated)
=================================

API governance endpoints for introspection and metrics.

Consolidated from:
    - meta_router.py (routing truth endpoint)
    - metrics_router.py (prometheus metrics)

Endpoints:
    GET /api/_meta/routing-truth  - List all mounted routes
    GET /api/_meta/metrics        - Prometheus exposition
"""
from __future__ import annotations

import os
from typing import Any, Dict, List

from fastapi import APIRouter, Request
from fastapi.responses import PlainTextResponse
from fastapi.routing import iter_route_contexts

from .endpoint_stats import snapshot_prometheus_text
from ..observability.metrics import render_prometheus as render_rmos_cam_metrics


router = APIRouter(prefix="/api/_meta", tags=["Meta", "Governance"])


# ===========================================================================
# ROUTING TRUTH ENDPOINTS
# ===========================================================================

def _get_routes_from_app(app: Any) -> List[Dict[str, Any]]:
    """Every served route, through included routers (TH-02).

    On FastAPI 0.137 an included router is a wrapper object, so a plain loop
    over ``app.routes`` saw 6 of 1,157 routes. ``iter_route_contexts`` descends
    the wrappers. Paths use ``path_format`` (``{file_path}``, as OpenAPI writes
    it). FastAPI 0.137.2 gives a websocket context an empty path; the route's
    own path is used then, which carries no include prefix. A test compares this
    list with the CI walker, so a prefixed websocket or an ``app.mount()`` fails
    there rather than here.
    """
    routes = []
    for context in iter_route_contexts(app.routes):
        route = context.original_route
        is_socket = "WebSocket" in type(route).__name__
        path = context.path_format or getattr(route, "path_format", None) or getattr(route, "path", "")
        methods = {"WEBSOCKET"} if is_socket else set(context.methods or ())
        endpoint = context.endpoint or getattr(route, "endpoint", None)
        routes.append({
            "path": path,
            "methods": sorted(methods - {"HEAD", "OPTIONS"}),
            "name": context.name or getattr(route, "name", "") or "",
            "endpoint": getattr(endpoint, "__name__", "") if endpoint else "",
        })
    return sorted(routes, key=lambda r: r["path"])


@router.get("/routing-truth")
async def routing_truth(request: Request) -> Dict[str, Any]:
    """
    Return all mounted routes for CI validation.

    Used by scripts/check_routing_truth.py to compare
    runtime routes against services/api/app/data/endpoint_truth.json.
    """
    routes = _get_routes_from_app(request.app)
    return {
        "routes": routes,
        "count": len(routes),
    }


# ===========================================================================
# METRICS ENDPOINTS
# ===========================================================================

def _enabled() -> bool:
    v = (os.getenv("ENDPOINT_METRICS_ENABLED") or "true").strip().lower()
    return v not in {"0", "false", "no", "off"}


def _rmos_metrics_enabled() -> bool:
    v = (os.getenv("RMOS_METRICS_ENABLED") or "true").strip().lower()
    return v not in {"0", "false", "no", "off"}


@router.get("/metrics", response_class=PlainTextResponse)
def metrics():
    """
    Prometheus exposition endpoint.

    Env:
      ENDPOINT_METRICS_ENABLED=true|false
      ENDPOINT_METRICS_MAX_SERIES=2000            # cap series
      ENDPOINT_METRICS_OTHER_LABEL=__other__      # overflow bucket
      ENDPOINT_OTEL_ENABLED=true|false            # optional OTEL emission elsewhere
      RMOS_METRICS_ENABLED=true|false             # H7.2.2 CAM endpoint metrics
    """
    if not _enabled():
        return PlainTextResponse("# metrics disabled\n", status_code=404)

    parts = [snapshot_prometheus_text()]

    # H7.2.2: Append RMOS CAM endpoint metrics if enabled
    if _rmos_metrics_enabled():
        parts.append(render_rmos_cam_metrics())

    return PlainTextResponse("".join(parts), media_type="text/plain; version=0.0.4")


__all__ = ["router"]
