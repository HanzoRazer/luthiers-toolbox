"""
RMOS MVP Router

MVP wrapper endpoints for DXF-to-GRBL conversion.
Extracted from stub_routes.py during decomposition.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile

from ..cam.generator_readiness_pocket import _readiness_gate
from .runs_v2.attachments import put_bytes_attachment, put_json_attachment
from .runs_v2.schemas import RunAttachment


router = APIRouter(tags=["rmos", "mvp"])


@router.post("/wrap/mvp/dxf-to-grbl")
async def dxf_to_grbl(
    file: UploadFile = File(...),
    tool_d: float = Form(6.0),
    stepover: float = Form(0.4),
    stepdown: float = Form(2.0),
    z_rough: float = Form(-3.0),
    feed_xy: float = Form(1000.0),
    feed_z: float = Form(300.0),
    rapid: float = Form(3000.0),
    safe_z: float = Form(10.0),
    strategy: str = Form("Spiral"),
    layer_name: str = Form("0"),
    climb: bool = Form(True),
    margin: float = Form(0.0),
    post_id: str = Form("GRBL"),  # POCKET-R8b: unknown -> 422
    spindle_rpm: int = Form(18000, ge=0, le=30000),
    spindle_dwell_ms: int = Form(2000, ge=0, le=10000),
) -> Dict[str, Any]:
    """
    Convert DXF to GRBL G-code (MVP workflow).

    Wired to real DXF parsing + adaptive toolpath + G-code generation.
    Creates RMOS run artifact with full attachment persistence.

    Spindle control:
        spindle_rpm: Spindle speed in RPM (default 18000 for wood routing).
                     Set to 0 to omit spindle commands entirely (dry run mode).
        spindle_dwell_ms: Post-spindle dwell in milliseconds (default 2000).
                          Allows spindle to reach target RPM before cutting.
        spindle_rpm 0 is a dry run: a program that would cut below Z0 is
        refused (422), never emitted (POCKET-R8b).

    POCKET-R8b: the program comes from build_program (post_id's header and
    footer, one program end, no trailing G0 X0 Y0); the decision reported is
    the one _enforce_safety_policy computed, not a constant GREEN.

    Contained: refused with 409 before the upload is read
    (POCKET-GCODE-CONTAINMENT-001).
    """
    _readiness_gate("rmos_mvp_dxf_to_grbl")
    import ezdxf
    from ..cam.planner_input_error import PlannerInputError
    from ..cam.pocket_program import build_program
    from ..cam.post_profiles import _load_post_profiles
    from ..routers.adaptive.plan_router import _enforce_safety_policy, plan as compute_plan
    from app.schemas.adaptive_schemas import Loop, PlanIn

    posts = sorted(_load_post_profiles())
    if post_id not in posts:
        raise HTTPException(422, {"reason": "UNKNOWN_POST", "message": f"Unknown post_id {post_id!r}. Available: {', '.join(posts)}"})

    run_id = f"RUN-DXF-{uuid.uuid4().hex[:12].upper()}"
    attachments: List[RunAttachment] = []

    try:
        dxf_bytes = await file.read()
        dxf_sha = hashlib.sha256(dxf_bytes).hexdigest()

        dxf_att, _ = put_bytes_attachment(
            dxf_bytes,
            kind="dxf_input",
            mime="application/dxf",
            filename=file.filename or "input.dxf",
            ext=".dxf",
        )
        attachments.append(dxf_att)

        import tempfile
        import os as os_module
        fd, tmp_path = tempfile.mkstemp(suffix=".dxf")
        try:
            os_module.close(fd)
            with open(tmp_path, "wb") as f:
                f.write(dxf_bytes)
            doc = ezdxf.readfile(tmp_path)
        finally:
            if os_module.path.exists(tmp_path):
                os_module.unlink(tmp_path)

        msp = doc.modelspace()
        loops: List[List[tuple]] = []

        for entity in msp:
            if entity.dxftype() == "LWPOLYLINE":
                if layer_name == "0" or entity.dxf.layer == layer_name:
                    pts = [(p[0], p[1]) for p in entity.get_points()]
                    if len(pts) >= 3:
                        if pts[0] != pts[-1]:
                            pts.append(pts[0])
                        loops.append(pts)
            elif entity.dxftype() == "POLYLINE":
                if layer_name == "0" or entity.dxf.layer == layer_name:
                    pts = [(v.dxf.location.x, v.dxf.location.y) for v in entity.vertices]
                    if len(pts) >= 3:
                        if pts[0] != pts[-1]:
                            pts.append(pts[0])
                        loops.append(pts)

        if not loops:
            return {
                "ok": False,
                "run_id": run_id,
                "gcode": None,
                "message": f"No closed polylines found on layer '{layer_name}'",
            }

        plan_in = PlanIn(
            loops=[Loop(pts=loop) for loop in loops],
            tool_d=tool_d,
            stepover=stepover,
            stepdown=stepdown,
            # POCKET-R7a: real PlanIn names (these four were silently dropped). Step 8b finishes this route.
            z_rough=z_rough,
            feed_xy=feed_xy,
            feed_z=feed_z,
            machine_rapid=rapid,
            safe_z=safe_z,
            strategy=strategy,
            climb=climb,
            margin=margin,  # POCKET-R8b: was not passed
        )

        # POCKET-R8b: report the decision the policy computed (RED raises 409 here)
        feasibility, risk_level, _ = _enforce_safety_policy(plan_in.model_dump(mode="json"))
        plan_result = compute_plan(plan_in)

        plan_att, _, plan_sha = put_json_attachment(
            plan_result,
            kind="cam_plan",
            filename="cam_plan.json",
        )
        attachments.append(plan_att)

        # POCKET-R8b: the one program builder. This used to read each move's
        # "cmd" (the planner writes "code"), so every rapid and arc became G1.
        try:
            gcode_text = build_program(
                plan_result.get("moves", []), post_id, spindle_rpm,
                spindle_dwell_s=spindle_dwell_ms / 1000.0,
            )
        except PlannerInputError as e:
            raise HTTPException(422, {"reason": "PLANNER_INPUT_OUT_OF_RANGE", "message": str(e)}) from e

        gcode_att, _ = put_bytes_attachment(
            gcode_text.encode(),
            kind="gcode",
            mime="text/plain",
            filename=f"{run_id}.nc",
            ext=".nc",
        )
        gcode_sha = gcode_att.sha256
        attachments.append(gcode_att)

        return {
            "ok": True,
            "run_id": run_id,
            "gcode": {
                "inline": True,
                "text": gcode_text,
            },
            "decision": {
                "risk_level": risk_level,
                "export_allowed": True,  # a blocking decision raised 409 above
            },
            "feasibility": {
                "rules_triggered": list(((feasibility.get("safety") or {}).get("details") or {}).get("rules_triggered") or []),
            },
            "attachments": [a.model_dump() for a in attachments],
            "hashes": {
                "dxf_input": dxf_sha,
                "gcode": gcode_sha,
            },
            "mode": "mvp",
            "stats": plan_result.get("stats", {}),
        }

    except (OSError, ezdxf.DXFError) as e:
        # POCKET-R8b: only an unreadable upload is reported this way. This used
        # to catch every ValueError/TypeError/KeyError/AttributeError/IndexError
        # too, so a real defect came back as 200 ok:false (open item 30).
        return {
            "ok": False,
            "run_id": run_id,
            "gcode": None,
            "message": f"DXF could not be read: {str(e)}",
        }
