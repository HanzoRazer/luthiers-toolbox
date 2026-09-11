# GOVERNANCE:
# SYSTEM: BLUEPRINT_READER_MVP
# STATUS: PROTECTED_PRODUCTION_BASELINE
# DOC: docs/governance/BLUEPRINT_READER_PROTECTION_RULES.md
# RULE: Do not alter production behavior without GOVERNANCE_APPROVED_CHANGE.

"""
Blueprint Vectorize Router (Consolidated)
==========================================

Single production endpoint for blueprint vectorization.
Thin HTTP wrapper that calls BlueprintOrchestrator.

Endpoint:
    POST /api/blueprint/vectorize

Author: Production Shop
"""

from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from ...auth.deps import get_optional_principal
from ...auth.principal import Principal
from ...services.blueprint_orchestrator import BlueprintOrchestrator
from ...services.blueprint_clean import CleanupMode
from ...services.blueprint_limits import LIMITS
from ...utils.stage_timer import is_debug_enabled

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Blueprint Vectorize"])

# Singleton orchestrator instance
_orchestrator = BlueprintOrchestrator()


# ─── Response Models (Canonical Schema) ───────────────────────────────────────

class SVGArtifact(BaseModel):
    present: bool = False
    content: str = ""
    path_count: int = 0


class DXFArtifact(BaseModel):
    present: bool = False
    base64: str = ""
    entity_count: int = 0
    closed_contours: int = 0


class Artifacts(BaseModel):
    svg: SVGArtifact = SVGArtifact()
    dxf: DXFArtifact = DXFArtifact()


class Dimensions(BaseModel):
    width_mm: float = 0.0
    height_mm: float = 0.0


class Selection(BaseModel):
    """Contour selection diagnostics."""
    candidate_count: int = 0
    selected_index: Optional[int] = None
    selection_score: float = 0.0
    runner_up_score: float = 0.0
    winner_margin: float = 0.0
    reasons: list[str] = []


class Recommendation(BaseModel):
    """Product acceptance recommendation."""
    action: str = "reject"  # accept | review | reject
    confidence: float = 0.0
    reasons: list[str] = []


class Deprecation(BaseModel):
    """Deprecation signal for legacy field migration."""
    legacy_fields_present: bool = False  # Blueprint has no legacy fields
    remove_after: str = "n/a"
    canonical_fields: list[str] = [
        "artifacts",
        "selection",
        "recommendation",
        "processed",
    ]


class BlueprintVectorizeResponse(BaseModel):
    """
    Canonical blueprint vectorizer response.

    ok = true ONLY when recommendation.action == "accept".
    processed = true when pipeline completed (transport-level).
    """
    ok: bool
    processed: bool = True
    stage: str = "complete"
    error: str = ""
    warnings: list[str] = []
    artifacts: Artifacts = Artifacts()
    dimensions: Dimensions = Dimensions()
    selection: Selection = Selection()
    recommendation: Recommendation = Recommendation()
    metrics: dict = {}
    debug: Optional[dict] = None
    deprecation: Optional[Deprecation] = None


# ─── Endpoint ─────────────────────────────────────────────────────────────────

@router.post("/vectorize", response_model=BlueprintVectorizeResponse)
async def vectorize_blueprint(
    file: UploadFile = File(...),
    page_num: int = Form(0),
    target_height_mm: Optional[float] = Form(None),
    min_contour_length_mm: float = Form(100.0),
    close_gaps_mm: float = Form(1.0),
    debug: bool = Form(False),
    mode: str = Form("refined"),
    spec_name: Optional[str] = Form(None),
    reinsert_text: bool = Form(False),
    apply_suggested_scale: bool = Form(False),
    user_scale_factor: Optional[float] = Form(None, gt=0),
    scale_reason: Optional[str] = Form(None),
    principal: Optional[Principal] = Depends(get_optional_principal),
):
    """
    Vectorize a blueprint image or PDF to SVG + DXF.

    Single consolidated endpoint that:
    1. Loads image/PDF
    2. Runs edge detection
    3. Traces contours
    4. Filters/cleans contours
    5. Generates SVG preview
    6. Generates DXF output
    7. Validates both artifacts
    8. Returns canonical artifacts schema

    Args:
        file: Image (JPEG/PNG) or PDF file
        page_num: Page number for PDFs (0-indexed)
        target_height_mm: Image height in mm. Omitted: the orchestrator assumes
              500 mm and reports that assumption as a scale finding
        min_contour_length_mm: Minimum contour length to keep
        close_gaps_mm: Maximum gap to close between endpoints
        debug: Include stage timings in response (requires VECTORIZER_DEBUG=1)
        mode: Cleanup mode:
              - "refined" for current logic (default)
              - "baseline" for stable pre-grouping behavior
              - "restored_baseline" for historical 86c49526 behavior
              - "layered_dual_pass" for classified layers (BODY, BRACING, etc.)
              - "enhanced" for full edge detail (1M+ entities)
              - "cam_ready_r2000" for paid-tier CAM output (R2000 LWPOLYLINE, requires auth)
              - "v2_raw" for March 2026 fidelity on PDF blueprints (experimental recovery)
              - "photo_v2" for photographic image extraction (experimental recovery)
        spec_name: Instrument spec for scale validation (e.g., "dreadnought", "benedetto_17").
              The validator reports a suggested scale in metrics.scale; it is not applied.
        reinsert_text: Extract text from image and add as TEXT entities on separate layer
        apply_suggested_scale: Declared transformation: apply the validator's suggested
              scale (layered_dual_pass, cam_ready_r2000). The response keeps a copy of
              the untransformed DXF and the provenance in metrics.scale.transformation.
        user_scale_factor: Declared transformation with a user-given factor
        scale_reason: Reason recorded with the transformation

    Returns:
        BlueprintVectorizeResponse with artifacts.svg and artifacts.dxf
    """
    # Auth check for paid-tier mode
    if mode.lower() == "cam_ready_r2000" and principal is None:
        raise HTTPException(
            status_code=401,
            detail={
                "error": "paid_tier_required",
                "message": "CAM-ready R2000 output requires paid tier authentication",
            },
        )

    # Read file content
    file_bytes = await file.read()
    filename = file.filename or "upload"

    # Guardrail: reject oversized uploads
    if not file_bytes:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    if len(file_bytes) > LIMITS.max_upload_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"Blueprint file exceeds {LIMITS.max_upload_mb} MB limit. Please upload a smaller file.",
        )

    # Check if debug output is allowed
    include_debug = debug and is_debug_enabled()

    # Parse cleanup mode (default to refined if invalid)
    try:
        cleanup_mode = CleanupMode(mode.lower())
    except ValueError:
        cleanup_mode = CleanupMode.REFINED

    # Delegate to orchestrator
    result = _orchestrator.process_file(
        file_bytes=file_bytes,
        filename=filename,
        page_num=page_num,
        target_height_mm=target_height_mm,
        min_contour_length_mm=min_contour_length_mm,
        close_gaps_mm=close_gaps_mm,
        debug=include_debug,
        mode=cleanup_mode,
        spec_name=spec_name,
        reinsert_text=reinsert_text,
        apply_suggested_scale=apply_suggested_scale,
        user_scale_factor=user_scale_factor,
        scale_reason=scale_reason,
    )

    # Convert to response dict
    response_dict = result.to_response_dict(include_debug=include_debug)

    return BlueprintVectorizeResponse(**response_dict)
