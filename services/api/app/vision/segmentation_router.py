"""Vision Segmentation Router - AI Vision/Segmentation Endpoints.

Provides:
- POST /segment - Segment guitar body from image
- POST /photo-to-gcode - Complete pipeline: Photo → AI → DXF → G-code

LANE: PRODUCER (analyzes images via AI, writes to CAS)
"""
# NOTE: Do NOT use "from __future__ import annotations" here - causes Pydantic ForwardRef issues
from typing import Optional, Dict, Any, List, Union

from fastapi import APIRouter, HTTPException, UploadFile, File, Form, Request

from app.middleware.rate_limit import limiter, rate_limit_tier

from app.ai.transport import get_vision_client
from app.cam.generator_readiness_pocket import _readiness_gate
from app.rmos.runs_v2.attachments import put_bytes_attachment
from app.vision.schemas import (
    SegmentResponse,
    PhotoToGcodeResponse,
)
from app.vision.segmentation_service import (
    GuitarSegmentationService,
    SegmentationError,
)

router = APIRouter(tags=["Vision", "Segmentation"])


def _blob_download_url(sha256: str) -> str:
    """Return browser-loadable URL for CAS blob (same-origin, no auth required)."""
    return f"/api/advisory/blobs/{sha256}/download"


@router.post("/segment", response_model=SegmentResponse, summary="Segment guitar body from image")
@limiter.limit(rate_limit_tier("ai"))
async def segment_guitar(
    request: Request,
    file: UploadFile = File(..., description="Guitar image (PNG, JPG, WebP)"),
    target_width_mm: float = Form(400.0, description="Target body width in mm"),
    simplify_tolerance_mm: float = Form(1.0, description="Simplification tolerance in mm"),
    guitar_category: str = Form("auto", description="Guitar type: auto, acoustic, electric, other"),
    output_format: str = Form("json", description="Output: json, dxf, svg, all"),
) -> SegmentResponse:
    """Segment guitar body from uploaded image using AI vision."""
    # Validate file type
    if file.content_type not in ("image/png", "image/jpeg", "image/webp"):
        return SegmentResponse(
            ok=False,
            error=f"Unsupported image type: {file.content_type}. Use PNG, JPG, or WebP."
        )

    # Read image bytes
    try:
        image_bytes = await file.read()
        if len(image_bytes) > 10 * 1024 * 1024:  # 10MB limit
            return SegmentResponse(
                ok=False,
                error="Image too large. Maximum size is 10MB."
            )
    except HTTPException:
        raise
    except (OSError, ValueError) as e:  # WP-1: governance catch-all — HTTP endpoint
        return SegmentResponse(ok=False, error=f"Failed to read image: {e}")

    # Initialize service
    try:
        vision_client = get_vision_client("openai")
        service = GuitarSegmentationService(vision_client)
    except HTTPException:
        raise
    except (ValueError, TypeError, RuntimeError, OSError) as e:  # WP-1: governance catch-all — HTTP endpoint
        raise HTTPException(status_code=503, detail=f"Vision service unavailable: {e}")

    # Run segmentation
    result = service.segment(
        image_bytes=image_bytes,
        target_width_mm=target_width_mm,
        simplify_tolerance_mm=simplify_tolerance_mm,
        guitar_category=guitar_category,
    )

    # Handle error
    if isinstance(result, SegmentationError):
        return SegmentResponse(
            ok=False,
            error=result.error,
            confidence=result.confidence,
        )

    # Build response
    response = SegmentResponse(
        ok=True,
        polygon=[[p[0], p[1]] for p in result.polygon_mm],
        confidence=result.confidence,
        guitar_type=result.guitar_type,
        point_count=result.point_count,
        target_width_mm=result.target_width_mm,
        target_height_mm=result.target_height_mm,
        notes=result.notes,
    )

    # Export to DXF if requested
    if output_format in ("dxf", "all"):
        try:
            dxf_bytes = service.export_to_dxf(result)
            attachment, _ = put_bytes_attachment(
                dxf_bytes,
                kind="advisory",
                mime="application/dxf",
                filename=f"guitar_body_{result.guitar_type}.dxf",
            )
            response.dxf_sha256 = attachment.sha256
            response.dxf_url = _blob_download_url(attachment.sha256)
        except HTTPException:
            raise
        except (ValueError, TypeError, OSError, RuntimeError) as e:  # WP-1: governance catch-all — HTTP endpoint
            response.notes += f" DXF export failed: {e}"

    # Export to SVG if requested
    if output_format in ("svg", "all"):
        try:
            svg_content = service.export_to_svg(result)
            svg_bytes = svg_content.encode("utf-8")
            attachment, _ = put_bytes_attachment(
                svg_bytes,
                kind="advisory",
                mime="image/svg+xml",
                filename=f"guitar_body_{result.guitar_type}.svg",
            )
            response.svg_sha256 = attachment.sha256
            response.svg_url = _blob_download_url(attachment.sha256)
        except HTTPException:
            raise
        except (ValueError, TypeError, OSError, RuntimeError) as e:  # WP-1: governance catch-all — HTTP endpoint
            response.notes += f" SVG export failed: {e}"

    return response


@router.post("/photo-to-gcode", response_model=PhotoToGcodeResponse, summary="Convert photo to G-code")
async def photo_to_gcode(
    file: UploadFile = File(..., description="Guitar image (PNG, JPG, WebP)"),
    target_width_mm: float = Form(400.0, description="Target body width in mm"),
    simplify_tolerance_mm: float = Form(1.0, description="Simplification tolerance"),
    guitar_category: str = Form("auto", description="Guitar type hint"),
    tool_diameter_mm: float = Form(6.0, description="Tool diameter in mm"),
    stepover: float = Form(0.45, description="Stepover fraction"),
    stepdown_mm: float = Form(2.0, description="Stepdown per pass in mm"),
    feed_rate_mm_min: float = Form(1200.0, description="Feed rate mm/min"),
    post_processor: str = Form("GRBL", description="Post processor (post_id); unknown -> 422"),
    final_depth_mm: float = Form(..., gt=0, description="Pocket depth in mm (positive); cut in stepdown passes"),
    plunge_feed_mm_min: float = Form(..., gt=0, description="Plunge feed in mm/min"),
    spindle_rpm: float = Form(..., gt=0, description="Spindle speed in rpm (required, no default; POCKET-R9b)"),
) -> PhotoToGcodeResponse:
    """Complete pipeline: Photo → AI Segmentation → DXF → G-code

    Contained: refused with 409 before the upload is read or segmented
    (POCKET-GCODE-CONTAINMENT-001).

    POCKET-R8d: the program comes from build_program (the post's header with
    its spindle-on line, one unit code, one program end). Final depth and
    plunge feed are required: the planner used to get z_rough=-stepdown (one
    pass) and its default plunge feed. An unknown post is 422 before the image
    is segmented. (plan() already answers a refused planner input with 422,
    POCKET-R7e.)
    """
    _readiness_gate("vision_photo_to_gcode")
    from app.cam.planner_input_error import PlannerInputError
    from app.cam.pocket_program import build_program
    from app.cam.post_profiles import _load_post_profiles
    from app.schemas.adaptive_schemas import Loop, PlanIn
    from app.routers.adaptive.plan_router import plan

    if post_processor not in _load_post_profiles():  # before the image is sent anywhere
        raise HTTPException(422, {"reason": "UNKNOWN_POST", "message": f"Unknown post_id {post_processor!r}. Available: {', '.join(_load_post_profiles())}"})

    # Validate file type
    if file.content_type not in ("image/png", "image/jpeg", "image/webp"):
        return PhotoToGcodeResponse(
            ok=False,
            error=f"Unsupported image type: {file.content_type}"
        )

    # Read image
    try:
        image_bytes = await file.read()
        if len(image_bytes) > 10 * 1024 * 1024:
            return PhotoToGcodeResponse(ok=False, error="Image too large (max 10MB)")
    except HTTPException:
        raise
    except (OSError, ValueError) as e:  # WP-1: governance catch-all — HTTP endpoint
        return PhotoToGcodeResponse(ok=False, error=f"Failed to read image: {e}")

    # Step 1: AI Segmentation
    try:
        vision_client = get_vision_client("openai")
        service = GuitarSegmentationService(vision_client)
        seg_result = service.segment(
            image_bytes=image_bytes,
            target_width_mm=target_width_mm,
            simplify_tolerance_mm=simplify_tolerance_mm,
            guitar_category=guitar_category,
        )
    except HTTPException:
        raise
    except (ValueError, TypeError, RuntimeError, OSError) as e:  # WP-1: governance catch-all — HTTP endpoint
        return PhotoToGcodeResponse(ok=False, error=f"Segmentation failed: {e}")

    if isinstance(seg_result, SegmentationError):
        return PhotoToGcodeResponse(
            ok=False,
            error=seg_result.error,
            confidence=seg_result.confidence,
        )

    # Step 2: Generate SVG preview
    svg_url = None
    try:
        svg_content = service.export_to_svg(seg_result)
        svg_bytes = svg_content.encode("utf-8")
        attachment, _ = put_bytes_attachment(
            svg_bytes,
            kind="advisory",
            mime="image/svg+xml",
            filename=f"guitar_body_{seg_result.guitar_type}_preview.svg",
        )
        svg_url = _blob_download_url(attachment.sha256)
    except HTTPException:
        raise
    except (ValueError, TypeError, OSError, RuntimeError):  # WP-1: governance catch-all — HTTP endpoint
        pass  # Non-fatal

    # Step 3: Generate DXF
    dxf_url = None
    try:
        dxf_bytes = service.export_to_dxf(seg_result)
        attachment, _ = put_bytes_attachment(
            dxf_bytes,
            kind="advisory",
            mime="application/dxf",
            filename=f"guitar_body_{seg_result.guitar_type}.dxf",
        )
        dxf_url = _blob_download_url(attachment.sha256)
    except HTTPException:
        raise
    except (ValueError, TypeError, OSError, RuntimeError) as e:  # WP-1: governance catch-all — HTTP endpoint
        return PhotoToGcodeResponse(
            ok=False,
            error=f"DXF generation failed: {e}",
            confidence=seg_result.confidence,
            guitar_type=seg_result.guitar_type,
        )

    # Step 4: Create CAM plan
    try:
        # Convert polygon to Loop format
        loop = Loop(pts=[tuple(p) for p in seg_result.polygon_mm])

        plan_request = PlanIn(
            loops=[loop],
            units="mm",
            tool_d=tool_diameter_mm,
            stepover=stepover,
            stepdown=stepdown_mm,
            margin=0.5,
            strategy="Spiral",
            feed_xy=feed_rate_mm_min,
            feed_z=plunge_feed_mm_min,
            safe_z=5.0,
            z_rough=-final_depth_mm,
            spindle_rpm=spindle_rpm,
        )

        # Call planner
        plan_result = plan(plan_request)
    except HTTPException:
        raise
    except (ValueError, TypeError, KeyError, RuntimeError) as e:  # WP-1: governance catch-all — HTTP endpoint
        return PhotoToGcodeResponse(
            ok=False,
            error=f"CAM planning failed: {e}",
            confidence=seg_result.confidence,
            guitar_type=seg_result.guitar_type,
            svg_preview_url=svg_url,
            dxf_url=dxf_url,
        )

    # Step 5: Generate G-code from plan
    gcode_url = None
    cam_stats = None
    try:
        # Convert plan moves to G-code
        moves = plan_result.get("moves", []) if isinstance(plan_result, dict) else plan_result.moves
        stats = plan_result.get("stats", {}) if isinstance(plan_result, dict) else plan_result.stats
        cam_stats = stats

        # POCKET-R8d: the one program builder (post header with spindle on, one G21, one M30)
        gcode_content = build_program(list(moves), post_processor, spindle_rpm)

        # Store G-code in CAS
        gcode_bytes = gcode_content.encode("utf-8")
        attachment, _ = put_bytes_attachment(
            gcode_bytes,
            kind="advisory",
            mime="text/plain",
            filename=f"guitar_body_{seg_result.guitar_type}_{post_processor}.nc",
        )
        gcode_url = _blob_download_url(attachment.sha256)
    except HTTPException:
        raise
    except PlannerInputError as e:  # POCKET-R9b: a builder refusal is 422, not ok:false
        raise HTTPException(422, {"reason": "PLANNER_INPUT_OUT_OF_RANGE", "message": str(e)}) from e
    except (KeyError, ValueError, TypeError, OSError, RuntimeError) as e:  # WP-1: governance catch-all — HTTP endpoint
        return PhotoToGcodeResponse(
            ok=False,
            error=f"G-code generation failed: {e}",
            confidence=seg_result.confidence,
            guitar_type=seg_result.guitar_type,
            svg_preview_url=svg_url,
            dxf_url=dxf_url,
        )

    return PhotoToGcodeResponse(
        ok=True,
        confidence=seg_result.confidence,
        guitar_type=seg_result.guitar_type,
        polygon_points=seg_result.point_count,
        svg_preview_url=svg_url,
        dxf_url=dxf_url,
        gcode_url=gcode_url,
        cam_stats=cam_stats,
    )


__all__ = ["router"]
