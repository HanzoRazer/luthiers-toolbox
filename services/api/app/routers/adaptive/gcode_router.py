"""
Adaptive Pocketing G-code Router
================================

G-code export endpoint for adaptive pocket toolpath.

LANE: OPERATION (GOVERNED)
Reference: docs/OPERATION_EXECUTION_GOVERNANCE_v1.md

Endpoints:
- POST /gcode: Export G-code with post-processor headers/footers
"""

import hashlib

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response, StreamingResponse

from app.middleware.rate_limit import limiter, rate_limit_tier

from app.cam.generator_readiness_pocket import _readiness_gate
from app.cam.planner_input_error import PlannerInputError
from app.cam.pocket_program import build_program, mcode_refusal
from app.schemas.adaptive_schemas import GcodeIn

from .helpers import _load_post_profiles, _safe_stem, refuse_feed_override_text
from .plan_router import PLANNER_INPUT_OUT_OF_RANGE, _enforce_safety_policy, plan

# Import run artifact persistence (OPERATION lane requirement).
#
# Persistence goes through `validate_and_persist`, the passthrough
# `FENCE_REGISTRY.json` (profile `artifact_authority`) prescribes: direct
# `RunArtifact()` construction outside `runs_v2` is fenced, and this route
# used to reach around that fence. Same principle the retract capability
# adopted in 001B — the module that grants authority is the module that
# shapes the record of it.
from ...rmos.runs_v2 import (
    create_run_id,
    validate_and_persist,
)

router = APIRouter(tags=["cam-adaptive"])


@router.post("/gcode", response_class=StreamingResponse)
@limiter.limit(rate_limit_tier("cam"))
def gcode(request: Request, body: GcodeIn) -> StreamingResponse:
    """
    Generate post-processor aware G-code for adaptive pocket (GOVERNED lane).

    This endpoint has full RMOS artifact persistence with SHA256 hashes.

    Transforms toolpath moves into machine-specific G-code with headers,
    footers, unit commands, metadata comments, and adaptive feed translation.

    Args:
        body: GcodeIn request model with geometry, machining params, and post config

    Returns:
        StreamingResponse with G-code file (.nc extension)
        Content-Type: application/octet-stream
        Content-Disposition: attachment; filename="<job_name>_<post>.nc"

    Raises:
        HTTPException 400: If loops invalid or post_id not found
        HTTPException 409: If safety policy blocks the operation

    Contained: refused with 409 before validation, feasibility or planning
    (POCKET-GCODE-CONTAINMENT-001).
    """
    _readiness_gate("adaptive_pocket_gcode")
    # Validate post_id if provided
    post_profiles = _load_post_profiles()
    if body.post_id:
        valid_post_ids = list(post_profiles.keys())
        if body.post_id not in valid_post_ids:
            raise HTTPException(400, f"Invalid post_id '{body.post_id}'. Available: {', '.join(valid_post_ids)}")

    # POCKET-R9a (D25, open items 58, 116): no G/M text from the request; no mode the controller rejects
    refuse_feed_override_text(body.adaptive_feed_override)
    refusal = mcode_refusal(body.post_id or "GRBL", body.adaptive_feed_override.dict() if body.adaptive_feed_override else None)
    if refusal:
        raise HTTPException(422, {"error": "INVALID_MODE", "message": refusal, "actual": "mcode"})

    # --- Server-side feasibility enforcement (RMOS-CONVERGE-001B-B2) ---
    #
    # This route used to inherit authority implicitly: it called plan(), which
    # gates internally, and then recorded RunDecision(risk_level="GREEN") with
    # feasibility_sha256 set to a hash of the *request*. Authority was really
    # being consumed, but the artifact did not say what the evaluator said — a
    # YELLOW plan was persisted as GREEN, against a hash that was not a
    # feasibility hash. The decision is now obtained explicitly, from the same
    # helper plan() uses, so the recorded decision is the one that authorised
    # the operation.
    #
    # This gate runs before any G-code exists. plan() re-evaluates internally;
    # compute_feasibility_internal is deterministic, so both agree.
    plan_request_dict = body.model_dump(mode="json")
    feasibility, risk_level, feas_hash = _enforce_safety_policy(plan_request_dict)

    # Generate toolpath using /plan logic
    plan_out = plan(body)

    # POCKET-R8a: one builder, and the bytes hashed are the bytes sent. This
    # used to be wrapped again by export_gcode (second header and footer) after
    # the hash was taken.
    post_id = body.post_id or "GRBL"
    try:
        program = build_program(
            plan_out["moves"],
            post_id,
            body.spindle_rpm,  # POCKET-R9b (D26): required on the request
            feed_override=body.adaptive_feed_override.dict() if body.adaptive_feed_override else None,
        ).encode("utf-8")
    except PlannerInputError as e:  # POCKET-R9a: a builder input check (the mcode refusal is above)
        raise HTTPException(422, {"reason": PLANNER_INPUT_OUT_OF_RANGE, "message": str(e)}) from e

    # Create artifact for OPERATION lane compliance.
    #
    # The decision and the feasibility hash both come from the gate above, so
    # the record cannot drift from the authority that granted it.
    gcode_hash = hashlib.sha256(program).hexdigest()

    run_id = create_run_id()
    validate_and_persist(
        run_id=run_id,
        mode="adaptive",
        tool_id="adaptive:gcode",
        event_type="adaptive_gcode_execution",
        status="OK",
        request_summary=plan_request_dict,
        feasibility=feasibility,
        feasibility_sha256=feas_hash,
        risk_level=risk_level,
        gcode_sha256=gcode_hash,
    )

    stem = _safe_stem(body.job_name)
    response = Response(
        content=program,
        media_type="text/plain",
        headers={"Content-Disposition": f'attachment; filename="{stem}_{post_id.lower()}.nc"'},
    )
    response.headers["X-Run-ID"] = run_id
    response.headers["X-GCode-SHA256"] = gcode_hash
    response.headers["X-ToolBox-Lane"] = "governed"
    return response
