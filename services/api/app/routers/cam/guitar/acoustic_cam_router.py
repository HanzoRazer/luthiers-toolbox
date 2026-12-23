"""Acoustic CAM Router — GEN-6

CAM operations for acoustic guitar bodies.

Endpoints:
    GET  /styles              - List available acoustic body styles
    POST /{style}/body/gcode  - Generate body perimeter G-code
    POST /{style}/soundhole/gcode - Generate soundhole routing G-code
    POST /{style}/binding/gcode   - Generate binding channel G-code
    POST /preview             - Preview outline without G-code (project_id: the
                                project's stored J-45 starting geometry)

LANE: CAM (G-code generation operations)
"""
from __future__ import annotations

import io
from contextlib import contextmanager
from typing import Any, Dict, Iterator, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from ....generators.acoustic_body_generator import (
    AcousticBodyGenerator,
    AcousticBodyStyle,
    list_acoustic_styles,
)
from ....generators.acoustic_holding_tabs import HoldingTabLayoutError
from ....generators.acoustic_j45_adapter import mould_review_for_project, starting_geometry_for_project

from ....cam.planner_input_error import PlannerInputError
from ....instrument_geometry.datum import DatumContractError
from ...adaptive.planner_input_422 import PLANNER_INPUT_OUT_OF_RANGE
from ....auth.deps import get_optional_principal
from ....auth.principal import Principal
from ....db.session import get_db
from ....projects.service import parse_design_state
from app.core.safety import safety_critical
from app.schemas.cam_profile import CutDirection
from ..._project_gcode_common import _get_project_or_404, _readiness_gate

router = APIRouter(tags=["Acoustic", "CAM", "GEN-6"])


# =============================================================================
# SCHEMAS
# =============================================================================


class MachineSettings(BaseModel):
    """Machine configuration for G-code generation."""
    safe_z_mm: float = Field(10.0, description="Safe Z height for rapid moves")
    rapid_z_mm: float = Field(3.0, description="Rapid Z above workpiece")
    feed_xy_mm_min: float = Field(1500.0, description="XY feed rate mm/min")
    feed_z_mm_min: float = Field(500.0, description="Z plunge feed rate mm/min")
    spindle_rpm: int = Field(
        ...,
        gt=0,
        strict=True,
        description="Spindle speed in rpm. Required. A strict integer. There is no default.",
    )
    machine_profile_id: Optional[str] = Field(
        None,
        description="D27 machine profile. When set, the spindle speed is checked against spindle.max_rpm.",
    )

    @field_validator("spindle_rpm", mode="before")
    @classmethod
    def _spindle_rpm_is_an_integer(cls, value: object) -> object:
        """A JSON boolean is an int to Pydantic. It is not a spindle speed."""
        if isinstance(value, bool):
            raise ValueError("spindle_rpm must be an integer (there is no default spindle speed)")
        return value


def _defined_cut_direction(value: str) -> str:
    """Climb and conventional are the operations these routes cut. The other names are not."""
    if value in ("manual", "mixed"):
        raise ValueError("manual and mixed are not defined")
    return value


class PerimeterRequest(BaseModel):
    """Request for body perimeter G-code."""
    cut_direction: CutDirection = Field(
        ...,
        description="Required. Climb or conventional. Manual and mixed are not defined.",
    )
    tool_diameter_mm: float = Field(6.35, description="End mill diameter (1/4\" = 6.35mm)")
    total_depth_mm: float = Field(12.7, description="Total cut depth (1/2\" = 12.7mm)")
    stepdown_mm: float = Field(3.0, description="Depth per pass")
    tab_count: int = Field(
        8,
        ge=1,
        description="Holding tabs. An integer >= 1. Zero is not a no-tabs mode.",
    )
    tab_width_mm: float = Field(15.0, gt=0, description="Tab width in millimetres")
    tab_height_mm: float = Field(3.0, description="Tab height")
    scale: float = Field(1.0, description="Scale factor (1.0 = full size)")
    machine: MachineSettings

    @field_validator("cut_direction")
    @classmethod
    def _cut_direction_is_defined(cls, value: str) -> str:
        return _defined_cut_direction(value)


class SoundholeRequest(BaseModel):
    """Request for soundhole G-code."""
    tool_diameter_mm: float = Field(6.35, description="End mill diameter")
    soundhole_diameter_mm: float = Field(101.6, description="Soundhole diameter (4\" = 101.6mm)")
    depth_mm: float = Field(3.5, description="Top thickness")
    stepdown_mm: float = Field(1.0, description="Depth per pass")
    scale: float = Field(1.0, description="Scale factor")
    machine: MachineSettings


class BindingRequest(BaseModel):
    """Request for binding channel G-code."""
    cut_direction: CutDirection = Field(
        ...,
        description="Required. Climb or conventional. Manual and mixed are not defined.",
    )
    channel_width_mm: float = Field(2.0, description="Binding channel width")
    channel_depth_mm: float = Field(2.0, description="Binding channel depth")
    tool_diameter_mm: float = Field(2.0, description="Slot cutter or end mill diameter")
    stepdown_mm: float = Field(0.5, description="Depth per pass")
    scale: float = Field(1.0, description="Scale factor")
    machine: MachineSettings

    @field_validator("cut_direction")
    @classmethod
    def _cut_direction_is_defined(cls, value: str) -> str:
        return _defined_cut_direction(value)


class OutlinePreviewRequest(BaseModel):
    """Request for outline preview (no G-code)."""
    style: str = Field("dreadnought", description="Acoustic body style")
    scale: float = Field(1.0, description="Scale factor")
    include_svg: bool = Field(True, description="Include SVG representation")
    include_mould_review: bool = Field(False, description="Include the saved J-45 project mould review; no machine output")
    project_id: Optional[str] = Field(
        None,
        description="Preview this project's stored starting geometry instead of the unscoped style outline.",
    )


class GCodeResponse(BaseModel):
    """G-code generation response (for non-streaming)."""
    ok: bool
    style: str
    operation: str
    gcode: str
    line_count: int
    stats: Dict[str, Any] = {}


# =============================================================================
# HELPERS
# =============================================================================


def _validate_style(style: str) -> AcousticBodyStyle:
    """Validate and normalize style parameter."""
    style_lower = style.lower().replace("-", "_").replace(" ", "_")

    # Handle aliases
    if style_lower in ("om", "000", "triple_o"):
        return AcousticBodyStyle.OM
    if style_lower in ("oo", "00", "double_o", "martin_oo"):
        return AcousticBodyStyle.OO

    try:
        return AcousticBodyStyle(style_lower)
    except ValueError:
        available = [s.value for s in AcousticBodyStyle]
        raise HTTPException(
            status_code=400,
            detail=f"Unknown style: '{style}'. Available: {available}"
        )


def _create_generator(style: AcousticBodyStyle, scale: float, machine: MachineSettings) -> AcousticBodyGenerator:
    """Create generator with machine settings. J-45 cuts from the v5 perimeter."""
    resolved = None
    if style is AcousticBodyStyle.J45:
        from ....instrument_geometry.body.j45_v5 import resolve_brunel_v5

        resolved = resolve_brunel_v5()
    return AcousticBodyGenerator(
        style=style,
        scale=scale,
        safe_z=machine.safe_z_mm,
        rapid_z=machine.rapid_z_mm,
        feed_xy=machine.feed_xy_mm_min,
        feed_z=machine.feed_z_mm_min,
        spindle_rpm=machine.spindle_rpm,
        machine_profile_id=machine.machine_profile_id,
        resolved_j45=resolved,
    )


@contextmanager
def _datum_refusal() -> Iterator[None]:
    """Turn a generator's datum-contract refusal into 422, not an unhandled 500.

    The generator refuses J-45 G-code at the emission boundary. Today the
    readiness gate refuses these routes first; this keeps the refusal a 422 if
    that gate is lifted.
    """
    try:
        yield
    except DatumContractError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "DATUM_CONTRACT_REFUSED", "datum_code": exc.code, "reason": str(exc)},
        ) from exc
    except PlannerInputError as exc:
        raise HTTPException(
            status_code=422,
            detail={"reason": PLANNER_INPUT_OUT_OF_RANGE, "message": str(exc)},
        ) from exc


def _gcode_streaming_response(gcode: str, filename: str) -> StreamingResponse:
    """Create streaming response for G-code download."""
    return StreamingResponse(
        io.BytesIO(gcode.encode("utf-8")),
        media_type="text/plain",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Content-Type-Options": "nosniff",
        }
    )


# =============================================================================
# ENDPOINTS
# =============================================================================


@router.get("/styles")
def list_styles() -> Dict[str, Any]:
    """
    List all available acoustic body styles.

    Returns list of styles with dimensions and outline availability.
    """
    styles = list_acoustic_styles()
    return {
        "ok": True,
        "category": "acoustic",
        "styles": styles,
        "count": len(styles),
        "note": "Use style 'id' in POST /{style}/body/gcode endpoint"
    }


def _project_preview(
    request: OutlinePreviewRequest, style: AcousticBodyStyle, principal: Optional[Principal], db: Session,
) -> Dict[str, Any]:
    """The project's stored starting geometry. No fallback to the legacy outline."""
    if principal is None:
        raise HTTPException(status_code=401, detail="Sign in to preview a project's body outline.")
    project = _get_project_or_404(str(request.project_id), principal, db)
    if request.scale != 1.0:
        raise HTTPException(status_code=422, detail={
            "code": "PROJECT_GEOMETRY_NOT_SCALED", "reason": "A project's stored geometry is previewed at scale 1.0.",
        })
    with _datum_refusal():
        try:
            state = parse_design_state(project.data)
        except ValueError as exc:
            raise DatumContractError("bad_stored_geometry", str(exc)) from exc
        geometry = starting_geometry_for_project(state)
    if geometry is None:
        raise HTTPException(status_code=422, detail={
            "code": "NO_PROJECT_STARTING_GEOMETRY",
            "reason": "This project stores no starting geometry; only new J-45 projects carry one.",
        })
    if geometry.outline.style != style.value:
        raise HTTPException(status_code=422, detail={
            "code": "STYLE_MISMATCH",
            "reason": f"The project's body is '{geometry.outline.style}', not '{style.value}'.",
        })
    result = geometry.to_dict()
    result["ok"] = True
    result["project_id"] = str(project.id)
    if request.include_mould_review:
        result["mould_review"] = mould_review_for_project(geometry)
    if request.include_svg:
        result["svg"] = geometry.outline.to_svg(include_soundhole=True, include_centerline=True)
    return result


@router.post("/preview")
def preview_outline(
    request: OutlinePreviewRequest,
    principal: Optional[Principal] = Depends(get_optional_principal),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Preview acoustic body outline without G-code generation.

    Returns outline geometry, SVG, and acoustic properties. With project_id,
    returns that project's stored starting geometry (owner only).
    Unscoped J-45 uses the full-size Brunel v5 drawing only.
    """
    style_enum = _validate_style(request.style)
    if request.project_id is not None:
        return _project_preview(request, style_enum, principal, db)
    if request.include_mould_review:
        raise HTTPException(status_code=422, detail={
            "code": "MOULD_PROJECT_REQUIRED", "reason": "Mould review requires a saved project.",
        })
    if style_enum is AcousticBodyStyle.J45:
        from ....instrument_geometry.body.j45_v5 import resolve_brunel_v5

        with _datum_refusal():
            outline = AcousticBodyGenerator(
                style=style_enum, scale=request.scale, resolved_j45=resolve_brunel_v5(),
            ).generate_outline()
    else:
        outline = AcousticBodyGenerator(style=style_enum, scale=request.scale).generate_outline()

    result = outline.to_dict()
    result["ok"] = True

    if request.include_svg:
        result["svg"] = outline.to_svg(
            include_soundhole=True,
            include_centerline=True
        )

    return result


@router.post("/{style}/body/gcode")
@safety_critical
def generate_body_perimeter(
    style: str,
    request: PerimeterRequest,
    download: bool = Query(True, description="Return as .nc file download")
) -> Any:
    """
    Generate body perimeter G-code for the specified acoustic style.

    Includes holding tabs for workholding.
    """
    _readiness_gate("acoustic_body")
    style_enum = _validate_style(style)
    generator = _create_generator(style_enum, request.scale, request.machine)

    with _datum_refusal():
        try:
            gcode = generator.generate_perimeter_gcode(
                tool_diameter_mm=request.tool_diameter_mm,
                total_depth_mm=request.total_depth_mm,
                stepdown_mm=request.stepdown_mm,
                tab_count=request.tab_count,
                tab_width_mm=request.tab_width_mm,
                tab_height_mm=request.tab_height_mm,
                cut_direction=request.cut_direction,
            )
        except HoldingTabLayoutError as exc:
            raise HTTPException(
                status_code=422,
                detail={"code": "HOLDING_TAB_LAYOUT", "reason": str(exc)},
            ) from exc

    if download:
        filename = f"{style_enum.value}_body_perimeter.nc"
        return _gcode_streaming_response(gcode, filename)

    return GCodeResponse(
        ok=True,
        style=style_enum.value,
        operation="body_perimeter",
        gcode=gcode,
        line_count=len(gcode.splitlines()),
        stats={
            "tool_diameter_mm": request.tool_diameter_mm,
            "total_depth_mm": request.total_depth_mm,
            "tab_count": request.tab_count,
        }
    )


@router.post("/{style}/soundhole/gcode")
@safety_critical
def generate_soundhole(
    style: str,
    request: SoundholeRequest,
    download: bool = Query(True, description="Return as .nc file download")
) -> Any:
    """
    Generate soundhole routing G-code.

    Creates circular soundhole cut through guitar top.
    """
    _readiness_gate("acoustic_soundhole")
    style_enum = _validate_style(style)
    generator = _create_generator(style_enum, request.scale, request.machine)
    generator.soundhole_diameter_mm = request.soundhole_diameter_mm

    with _datum_refusal():
        gcode = generator.generate_soundhole_gcode(
            tool_diameter_mm=request.tool_diameter_mm,
            depth_mm=request.depth_mm,
            stepdown_mm=request.stepdown_mm,
        )

    if download:
        filename = f"{style_enum.value}_soundhole.nc"
        return _gcode_streaming_response(gcode, filename)

    return GCodeResponse(
        ok=True,
        style=style_enum.value,
        operation="soundhole",
        gcode=gcode,
        line_count=len(gcode.splitlines()),
        stats={
            "soundhole_diameter_mm": request.soundhole_diameter_mm,
            "tool_diameter_mm": request.tool_diameter_mm,
        }
    )


@router.post("/{style}/binding/gcode")
@safety_critical
def generate_binding_channel(
    style: str,
    request: BindingRequest,
    download: bool = Query(True, description="Return as .nc file download")
) -> Any:
    """
    Generate binding channel routing G-code.

    Creates ledge around body perimeter for binding strip.
    """
    _readiness_gate("acoustic_binding")
    style_enum = _validate_style(style)
    generator = _create_generator(style_enum, request.scale, request.machine)

    with _datum_refusal():
        gcode = generator.generate_binding_channel_gcode(
            channel_width_mm=request.channel_width_mm,
            channel_depth_mm=request.channel_depth_mm,
            tool_diameter_mm=request.tool_diameter_mm,
            stepdown_mm=request.stepdown_mm,
            cut_direction=request.cut_direction,
        )

    if download:
        filename = f"{style_enum.value}_binding_channel.nc"
        return _gcode_streaming_response(gcode, filename)

    return GCodeResponse(
        ok=True,
        style=style_enum.value,
        operation="binding_channel",
        gcode=gcode,
        line_count=len(gcode.splitlines()),
        stats={
            "channel_width_mm": request.channel_width_mm,
            "channel_depth_mm": request.channel_depth_mm,
        }
    )


__all__ = [
    "router",
    "MachineSettings",
    "PerimeterRequest",
    "SoundholeRequest",
    "BindingRequest",
    "OutlinePreviewRequest",
    "GCodeResponse",
]
