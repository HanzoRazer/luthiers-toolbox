"""
RMOS 2.0 API Routes
FastAPI router for feasibility, BOM, and toolpath endpoints.
"""
import logging

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from typing import Optional

from .api_contracts import (
    RmosContext,
    RmosFeasibilityResult,
    RmosBomResult,
    RmosToolpathPlan,
    compute_feasibility_for_design,
    compute_bom_for_design,
    generate_toolpaths_for_design
)
from app.cam.generator_readiness_contain import _readiness_gate

try:
    from ..art_studio.schemas import RosetteParamSpec
except (ImportError, AttributeError, ModuleNotFoundError):
    from .api_contracts import RosetteParamSpec

logger = logging.getLogger(__name__)

router = APIRouter()

# ======================
# Request Models
# ======================

class FeasibilityRequest(BaseModel):
    """Request body for feasibility check"""
    design: RosetteParamSpec = Field(..., description="Rosette design parameters")
    context: Optional[RmosContext] = Field(None, description="Manufacturing context (optional)")

class BomRequest(BaseModel):
    """Request body for BOM generation"""
    design: RosetteParamSpec = Field(..., description="Rosette design parameters")
    context: Optional[RmosContext] = Field(None, description="Manufacturing context (optional)")

class ToolpathRequest(BaseModel):
    """Request body for toolpath generation"""
    design: RosetteParamSpec = Field(..., description="Rosette design parameters")
    context: Optional[RmosContext] = Field(None, description="Manufacturing context (optional)")

# ======================
# Endpoints
# ======================

@router.post("/feasibility", response_model=RmosFeasibilityResult, tags=["RMOS"])
async def check_feasibility(request: FeasibilityRequest):
    """
    Check manufacturing feasibility for rosette design.
    
    Returns:
        RmosFeasibilityResult with score, risk bucket, warnings, and estimates
    
    Example:
        POST /api/rmos/feasibility
        {
          "design": {
            "outer_diameter_mm": 100.0,
            "inner_diameter_mm": 20.0,
            "ring_count": 3,
            "pattern_type": "herringbone"
          },
          "context": {
            "material_id": "maple",
            "tool_id": "end_mill_6mm",
            "use_shapely_geometry": true
          }
        }
    """
    try:
        # Use provided context or create default
        ctx = request.context if request.context else RmosContext()
        
        # Compute feasibility
        result = compute_feasibility_for_design(request.design, ctx)
        
        return result
        
    except HTTPException:  # WP-1: pass through HTTPException
        raise
    except (ValueError, TypeError, KeyError, AttributeError, ZeroDivisionError, RuntimeError) as e:  # WP-3: narrowed from except Exception
        logger.error("Feasibility computation failed: %s", e, exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Feasibility computation failed: {type(e).__name__}: {e}"
        )

@router.post("/bom", response_model=RmosBomResult, tags=["RMOS"])
async def generate_bom(request: BomRequest):
    """
    Generate Bill of Materials for rosette design.
    
    Returns:
        RmosBomResult with material requirements, tool IDs, and waste estimate
    
    Example:
        POST /api/rmos/bom
        {
          "design": {
            "outer_diameter_mm": 100.0,
            "inner_diameter_mm": 20.0,
            "ring_count": 3,
            "pattern_type": "herringbone"
          }
        }
    """
    try:
        # Use provided context or create default
        ctx = request.context if request.context else RmosContext()
        
        # Compute BOM
        result = compute_bom_for_design(request.design, ctx)
        
        return result
        
    except HTTPException:  # WP-1: pass through HTTPException
        raise
    except (ValueError, TypeError, KeyError, AttributeError, ZeroDivisionError, RuntimeError) as e:  # WP-3: narrowed from except Exception
        logger.error("BOM generation failed: %s", e, exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"BOM generation failed: {type(e).__name__}: {e}"
        )

@router.post("/toolpaths", response_model=RmosToolpathPlan, tags=["RMOS"])
async def generate_toolpaths(request: ToolpathRequest):
    """
    Generate toolpath plan for rosette design.
    
    Returns:
        RmosToolpathPlan with toolpath segments, length, time estimate, and warnings
    
    Example:
        POST /api/rmos/toolpaths
        {
          "design": {
            "outer_diameter_mm": 100.0,
            "inner_diameter_mm": 20.0,
            "ring_count": 3,
            "pattern_type": "herringbone"
          },
          "context": {
            "use_shapely_geometry": true
          }
        }
    """
    _readiness_gate("rmos_toolpaths")
    try:
        # Use provided context or create default
        ctx = request.context if request.context else RmosContext()
        
        # Generate toolpaths
        result = generate_toolpaths_for_design(request.design, ctx)
        
        return result
        
    except HTTPException:  # WP-1: pass through HTTPException
        raise
    except (ValueError, TypeError, KeyError, AttributeError, ZeroDivisionError, RuntimeError) as e:  # WP-3: narrowed from except Exception
        logger.error("Toolpath generation failed: %s", e, exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Toolpath generation failed: {type(e).__name__}: {e}"
        )

