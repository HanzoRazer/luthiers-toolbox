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

_RISK_RANK = {"GREEN": 0, "YELLOW": 1, "UNKNOWN": 2, "ERROR": 3, "RED": 4}
_SUMMED_STATS = ("length_mm", "area_mm2", "time_s", "time_s_classic", "volume_mm3", "move_count", "tight_segments", "trochoid_arcs")


def _join_at_safe_z(plans: List[Dict[str, Any]], safe_z: float) -> List[Dict[str, Any]]:
    """One move list for every pocket; between pockets the tool is at safe Z (POCKET-R8c)."""
    moves: List[Dict[str, Any]] = []
    for plan_result in plans:
        if moves and not (moves[-1].get("code") == "G0" and set(moves[-1]) <= {"code", "z"} and float(moves[-1]["z"]) >= safe_z):
            moves.append({"code": "G0", "z": safe_z})
        moves.extend(plan_result.get("moves", []))
    return moves


def _sum_stats(plans: List[Dict[str, Any]]) -> Dict[str, Any]:
    if len(plans) == 1:
        return plans[0].get("stats", {})
    stats = {k: sum((p.get("stats") or {}).get(k) or 0 for p in plans) for k in _SUMMED_STATS}
    stats["pockets"] = [p.get("stats", {}) for p in plans]
    return stats


def _plan_pockets(pockets, plan_kwargs: Dict[str, Any]):
    """Plan each (boundary, islands) pocket. Returns plans, worst risk, rules triggered."""
    from ..routers.adaptive.plan_router import _enforce_safety_policy, plan as compute_plan
    from app.schemas.adaptive_schemas import Loop, PlanIn

    plans, risk, rules = [], "GREEN", []
    for boundary, islands in pockets:
        plan_in = PlanIn(loops=[Loop(pts=boundary)] + [Loop(pts=i) for i in islands], **plan_kwargs)
        # POCKET-R8b: report the decision the policy computed (RED raises 409 here)
        feasibility, level, _ = _enforce_safety_policy(plan_in.model_dump(mode="json"))
        risk = max(risk, level, key=lambda r: _RISK_RANK.get(r, 2))
        for rule in ((feasibility.get("safety") or {}).get("details") or {}).get("rules_triggered") or []:
            if rule not in rules:
                rules.append(rule)
        plans.append(compute_plan(plan_in))
    return plans, risk, rules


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
    spindle_rpm: int = Form(..., gt=0, le=30000, examples=[12000]),  # POCKET-R9b (D26): required, no default
    spindle_dwell_ms: int = Form(2000, ge=0, le=10000),
) -> Dict[str, Any]:
    """
    Convert DXF to GRBL G-code (MVP workflow).

    Wired to real DXF parsing + adaptive toolpath + G-code generation.
    Creates RMOS run artifact with full attachment persistence.

    Spindle control:
        spindle_rpm: Spindle speed in RPM, required, > 0 (POCKET-R9b, D26:
                     no default; the old default was 18000, and 0 was a dry
                     run refused for any program that cuts).
        spindle_dwell_ms: Post-spindle dwell in milliseconds (default 2000).
                          Allows spindle to reach target RPM before cutting.
        The spindle line is written once, after safe Z and before the
        first cut (build_program).

    POCKET-R8b: the program comes from build_program (post_id's header and
    footer, one program end, no trailing G0 X0 Y0); the decision reported is
    the one _enforce_safety_policy computed, not a constant GREEN.

    POCKET-R8c: the upload passes enforce_dxf_validation, then
    app.cam.dxf_pockets.read_pockets finds every pocket (closed curves of any
    kind, nested by containment, scaled to mm by $INSUNITS). Each pocket is
    planned on its own and the programs are joined at safe Z. An open or
    unreadable entity, or crossing loops, is 422 DXF_POCKETS_UNREADABLE.
    layer_name "0" still means every layer.

    Contained: refused with 409 before the upload is read
    (POCKET-GCODE-CONTAINMENT-001).
    """
    _readiness_gate("rmos_mvp_dxf_to_grbl")
    import ezdxf
    from ..cam.dxf_pockets import DxfPocketError, read_pockets
    from ..cam.dxf_validation_gate import enforce_dxf_validation
    from ..cam.planner_input_error import PlannerInputError
    from ..cam.pocket_program import build_program
    from ..cam.post_profiles import _load_post_profiles

    posts = sorted(_load_post_profiles())
    if post_id not in posts:
        raise HTTPException(422, {"reason": "UNKNOWN_POST", "message": f"Unknown post_id {post_id!r}. Available: {', '.join(posts)}"})

    run_id = f"RUN-DXF-{uuid.uuid4().hex[:12].upper()}"
    attachments: List[RunAttachment] = []

    try:
        dxf_bytes = await file.read()
        dxf_sha = hashlib.sha256(dxf_bytes).hexdigest()
        # POCKET-R8c: the shared DXF gate first (422 on ERROR-level issues)
        enforce_dxf_validation(dxf_bytes, file.filename or "upload.dxf")

        dxf_att, _ = put_bytes_attachment(
            dxf_bytes,
            kind="dxf_input",
            mime="application/dxf",
            filename=file.filename or "input.dxf",
            ext=".dxf",
        )
        attachments.append(dxf_att)

        # POCKET-R8c: every closed curve, nested by containment, in mm. This
        # used to take only (LW)POLYLINE vertices, in drawing order, as one
        # boundary plus islands: circles, arcs, a second pocket and units
        # were all lost, and an open polyline was closed silently.
        unit_warnings: List[str] = []
        try:
            pockets = read_pockets(dxf_bytes, None if layer_name == "0" else layer_name, unit_warnings)
        except DxfPocketError as e:
            raise HTTPException(422, {"reason": "DXF_POCKETS_UNREADABLE", "message": str(e)}) from e

        plan_kwargs = dict(
            tool_d=tool_d, stepover=stepover, stepdown=stepdown, z_rough=z_rough,
            feed_xy=feed_xy, feed_z=feed_z, machine_rapid=rapid, safe_z=safe_z,
            strategy=strategy, climb=climb, margin=margin,
        )
        try:
            plans, risk_level, rules_triggered = _plan_pockets(pockets, plan_kwargs)
            # POCKET-R8b: the one program builder (it used to read "cmd", so
            # every rapid and arc became G1).
            gcode_text = build_program(
                _join_at_safe_z(plans, safe_z), post_id, spindle_rpm,
                spindle_dwell_s=spindle_dwell_ms / 1000.0,
            )
        except PlannerInputError as e:
            raise HTTPException(422, {"reason": "PLANNER_INPUT_OUT_OF_RANGE", "message": str(e)}) from e

        plan_att, _, plan_sha = put_json_attachment(
            plans[0] if len(plans) == 1 else {"pockets": plans},
            kind="cam_plan",
            filename="cam_plan.json",
        )
        attachments.append(plan_att)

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
                "rules_triggered": rules_triggered,
            },
            "pocket_count": len(pockets),
            "warnings": unit_warnings,
            "attachments": [a.model_dump() for a in attachments],
            "hashes": {
                "dxf_input": dxf_sha,
                "gcode": gcode_sha,
            },
            "mode": "mvp",
            "stats": _sum_stats(plans),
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
