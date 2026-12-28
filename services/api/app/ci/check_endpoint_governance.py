from __future__ import annotations

import sys
from typing import Dict, List, Tuple

from app.ci.manufacturing_output_walk import LiveRoute, walk_live
from app.governance.endpoint_registry import ENDPOINT_REGISTRY, EndpointStatus, lookup_endpoint


def collect_actual(app) -> Dict[Tuple[str, str], LiveRoute]:
    """(method, path) -> live route, through nested routers (F001).

    A plain loop over ``app.routes`` sees only top-level objects: 6 of 1,157
    on FastAPI 0.137. An empty or partly unreadable table raises, because a
    check that saw no routes has checked nothing.
    """
    live, unresolved = walk_live(app.routes)
    if unresolved:
        raise RuntimeError(f"route walk could not descend {len(unresolved)} node(s): {unresolved[:3]}")
    if not live:
        raise RuntimeError("route walk found 0 routes: nothing was checked")
    return {(r.method.upper(), r.path): r for r in live}


def main() -> int:
    from app.main import app

    actual = collect_actual(app)
    print(f"[check_endpoint_governance] live routes seen: {len(actual)}")

    failures: List[str] = []

    # 1) Registry entries must exist in app
    for (method, path_pattern), info in sorted(ENDPOINT_REGISTRY.items()):
        if (method, path_pattern) not in actual:
            failures.append(
                f"Registry lists {method} {path_pattern} as {info.status.value}, but route not found in app."
            )

    # 2) Legacy/Shadow routes should be annotated OR explicitly exempted
    #    (We only enforce this for routes that appear in ENDPOINT_REGISTRY.)
    for (method, path_pattern), route in sorted(actual.items()):
        info = lookup_endpoint(method, path_pattern)
        if not info:
            continue  # not governed yet

        if info.status in {EndpointStatus.LEGACY, EndpointStatus.SHADOW}:
            endpoint = getattr(route, "endpoint", None)
            anno = getattr(endpoint, "__endpoint_status__", None) if endpoint else None
            if not anno:
                failures.append(
                    f"{method} {path_pattern} is {info.status.value} in registry, but endpoint is missing @endpoint_meta(...) annotation."
                )

    if failures:
        print("[check_endpoint_governance] FAIL")
        for f in failures:
            print(f" - {f}")
        return 2

    print("[check_endpoint_governance] OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
