"""Drill Modal Router - Basic G81/G83 drilling cycles.

Provides:
- POST /gcode - Generate drilling G-code using modal cycles
- GET /info - Get drilling operation information

Total: 2 routes for basic modal drilling.

LANE: OPERATION (for /gcode endpoints)
LANE: UTILITY (for /info endpoints)
"""
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, Response
from pydantic import BaseModel, ConfigDict

from app.cam.drilling.operation_contract import spec_from_modal
from app.safety import safety_critical
from app.cam.generator_readiness_contain import _readiness_gate

try:
    from ....util.post_injection_helpers import build_post_context_v2, wrap_with_post_v2
    HAS_POST_HELPERS = True
except ImportError:
    HAS_POST_HELPERS = False


router = APIRouter(tags=["CAM", "Drilling"])


def _f(n: float) -> str:
    """Format float to 3 decimal places."""
    return f"{n:.3f}"


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------

class Hole(BaseModel):
    """Single hole definition.

    ``z`` is the canned-cycle target Z (G90), not physical hole depth.
    ``feed`` is per-hole.
    """
    x: float
    y: float
    z: float
    feed: float


class DrillReq(BaseModel):
    """Request model for drilling operation.

    ``Hole.z`` is a G-code target Z, not hole depth. ``tool`` is a tool
    number, not diameter. Optional ``hole_diameter_mm`` / ``surface_z_mm``
    complete the manufacturing contract when supplied; they are not used
    by G-code generation (RMOS-DRILLING-CONTRACT-001).
    """
    model_config = ConfigDict(json_schema_extra={"examples": [{"holes": [{"x": 10, "y": 10, "z": -40, "feed": 5000}]}]})  # output sweep body, open item 64  # noqa: E501
    holes: List[Hole]
    r_clear: Optional[float] = None
    peck_q: Optional[float] = None
    dwell_p: Optional[float] = None
    cycle: str = "G81"
    safe_z: float = 5.0
    units: str = "mm"
    hole_diameter_mm: Optional[float] = None
    surface_z_mm: Optional[float] = None

    # Post-processor parameters
    post: Optional[str] = None
    post_mode: Optional[str] = None
    machine_id: Optional[str] = None
    rpm: Optional[float] = None
    program_no: Optional[str] = None
    work_offset: Optional[str] = None
    tool: Optional[int] = None


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.post("/gcode", response_class=Response)
@safety_critical
def drill_gcode(req: DrillReq = Body(...)) -> Response:
    """Generate drilling G-code using modal cycles."""
    _readiness_gate("drilling_gcode")
    spec_from_modal(
        holes=[(h.x, h.y, h.z, h.feed) for h in req.holes],
        r_clear=req.r_clear,
        peck_q=req.peck_q,
        cycle=req.cycle,
        safe_z=req.safe_z,
        units=req.units,
        rpm=req.rpm,
        tool=req.tool,
        hole_diameter=req.hole_diameter_mm,
        surface_z=req.surface_z_mm,
    )
    cyc = req.cycle.upper().strip()
    if cyc not in ("G81", "G83"):
        cyc = "G81"

    if HAS_POST_HELPERS:
        ctx = build_post_context_v2(
            post=req.post,
            post_mode=req.post_mode,
            units=req.units,
            machine_id=req.machine_id,
            RPM=req.rpm,
            PROGRAM_NO=req.program_no,
            WORK_OFFSET=req.work_offset,
            TOOL=req.tool,
            SAFE_Z=req.safe_z,
            DWELL_P=req.dwell_p,
            PECK_Q=req.peck_q,
            R_CLEAR=req.r_clear
        )

    r_clear = _f(req.r_clear if req.r_clear is not None else 5.0)

    lines = [
        "G90",
        f"G0 Z{_f(req.safe_z)}",
    ]

    for h in req.holes:
        if cyc == "G81":
            dwell = f" P{_f(req.dwell_p)}" if req.dwell_p is not None else ""
            lines.append(f"G81 X{_f(h.x)} Y{_f(h.y)} Z{_f(h.z)} R{r_clear} F{_f(h.feed)}{dwell}")
        else:
            peck = _f(req.peck_q if req.peck_q is not None else 1.0)
            dwell = f" P{_f(req.dwell_p)}" if req.dwell_p is not None else ""
            lines.append(f"G83 X{_f(h.x)} Y{_f(h.y)} Z{_f(h.z)} R{r_clear} Q{peck} F{_f(h.feed)}{dwell}")

    lines.append("G80")
    body = "\n".join(lines) + "\n"
    resp = Response(content=body, media_type="text/plain; charset=utf-8")

    if HAS_POST_HELPERS:
        resp = wrap_with_post_v2(resp, ctx)

    return resp


@router.get("/info")
def drill_info() -> Dict[str, Any]:
    """Get drilling operation information."""
    return {
        "operation": "drilling",
        "description": "Modal drilling cycles (G81 simple, G83 peck drilling)",
        "supports_post_processors": HAS_POST_HELPERS,
        "cycles": {
            "G81": "Simple drilling with optional dwell at bottom",
            "G83": "Peck drilling with incremental depth (chip breaking)"
        },
    }


__all__ = ["router", "Hole", "DrillReq"]
