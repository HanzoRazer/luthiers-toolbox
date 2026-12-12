"""Adaptive Pocketing Schemas — Extracted from adaptive_router.py (Phase 9).

Pydantic models for adaptive pocket toolpath generation API.
Supports L.1, L.2, L.3, and M.1/M.4 feature sets.

See ADAPTIVE_POCKETING_MODULE_L.md for algorithm details.
"""

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

# Canonical CAM geometry contract (CONV-001 / LAB-013 WP-GEOM-3).
# Re-exported here because existing consumers import ``Loop`` from this module;
# see ``app.schemas.cam_geometry`` for the single definition.
from app.schemas.cam_geometry import Loop


class AdaptiveFeedOverride(BaseModel):
    """
    User override for adaptive feed mode at export time.

    Allows runtime override of post-processor profile defaults without
    modifying JSON configuration files. Used in /gcode and /batch_export
    endpoints to customize feed control behavior per request.

    Attributes:
        mode: Feed control mode ("comment", "inline_f", "mcode", or "inherit")
              "inherit" preserves post profile defaults
        slowdown_threshold: Threshold below which slowdown zone activates (0-1)
                           E.g., 0.95 means slowdown factor < 0.95 triggers zone
        inline_min_f: no longer accepted; any value is refused with 422
                     (POCKET-R9b, open item 117: the planner's feed is written as given)
        mcode_start, mcode_end: not accepted; refused with 422 (POCKET-R9a,
                     open item 116: M-codes come from the post profile only)

    Example:
        >>> override = AdaptiveFeedOverride(
        ...     mode="inline_f",
        ...     slowdown_threshold=0.9,
        ... )

    Notes:
        - All fields optional (defaults to "inherit" mode)
        - Only non-None fields override post profile
    """
    mode: Literal["comment", "inline_f", "mcode", "inherit"] = "inherit"
    slowdown_threshold: Optional[float] = None
    inline_min_f: Optional[float] = None
    mcode_start: Optional[str] = None
    mcode_end: Optional[str] = None


class PlanIn(BaseModel):
    """
    Request model for adaptive pocket toolpath planning.

    Supports L.1 (robust offsetting), L.2 (spiralizer + fillets + HUD),
    L.3 (trochoids + jerk-aware time), and M.1/M.4 (predictive feed modeling).

    Attributes:
        loops: List of closed polygons (first = outer boundary, rest = islands)
        units: Must be "mm"; anything else is refused with 422 UNITS_NOT_SUPPORTED (POCKET-R7b)
        tool_d: Tool diameter in units (0.5-50mm typical)
        stepover: Radial stepover as fraction of tool_d (0.3-0.7 typical)
        stepdown: Axial depth per pass in units (0.5-3mm typical)
        margin: Clearance from boundary in units (0.5-2mm typical)
        strategy: Toolpath strategy ("Spiral" or "Lanes")
        climb: Climb milling (True) vs conventional (False)
        feed_xy: Cutting feed rate in units/min (800-2000 typical)
        safe_z: Retract height above work in units (5-10mm typical)
        z_rough: Cutting depth in units (negative, e.g., -1.5mm)
        corner_radius_min: Min fillet radius at sharp corners (L.2, 0.5-25mm)
        slowdown_feed_pct: Feed reduction % in tight curves (L.2, 20-80%)
        use_trochoids: Enable trochoidal milling (L.3, default False)
        trochoid_radius: Trochoidal arc radius in mm (L.3, 1-3mm)
        trochoid_pitch: Trochoidal advance per arc in mm (L.3, 2-5mm)
        jerk_aware: Enable jerk-aware time estimation (L.3, default False)
        machine_feed_xy: Machine max feed in mm/min (L.3, 1200-3000)
        machine_rapid: Machine rapid rate in mm/min (L.3, 3000-8000)
        machine_accel: Machine acceleration in mm/s² (L.3, 500-1500)
        machine_jerk: Machine jerk limit in mm/s³ (L.3, 1000-3000)
        corner_tol_mm: Corner velocity tolerance in mm (L.3, 0.1-0.5)
        machine_profile_id: Machine profile ID for predictive feed (M.1)
        session_override_factor: Live session feed scale (M.4)

    Example:
        >>> plan_in = PlanIn(
        ...     loops=[Loop(pts=[(0,0), (100,0), (100,60), (0,60)])],
        ...     units="mm",
        ...     tool_d=6.0,
        ...     stepover=0.45,
        ...     strategy="Spiral",
        ...     feed_xy=1200.0
        ... )
    """
    # POCKET-R7a (P-04): an unknown name is refused (422), never silently dropped.
    model_config = ConfigDict(extra="forbid")

    # POCKET-R8a2: schema examples only (validation unchanged). The output
    # sweep builds each route's request from its schema; a required field
    # with no example makes the route INCONCLUSIVE.
    loops: List[Loop] = Field(..., examples=[[
        {"pts": [[0, 0], [100, 0], [100, 60], [0, 60]]},
        {"pts": [[40, 20], [60, 20], [60, 40], [40, 40]]},
    ]])
    units: str = "mm"
    tool_d: float = Field(..., examples=[6.0])
    stepover: float = 0.45
    stepdown: float = 2.0
    margin: float = 0.5
    strategy: str = "Spiral"
    climb: bool = True
    feed_xy: float = 1200.0
    # POCKET-R6b (D2): plunge feed; optional for planning, required for G-code.
    feed_z: float = Field(300.0, gt=0, description="Plunge feed in mm/min")
    safe_z: float = 5.0
    z_rough: float = -1.5
    # L.2 parameters:
    corner_radius_min: float = 1.0
    slowdown_feed_pct: float = 60.0
    # L.3 parameters:
    use_trochoids: bool = False
    trochoid_radius: float = 1.5
    trochoid_pitch: float = 3.0
    jerk_aware: bool = False
    machine_feed_xy: float = 1200.0
    machine_rapid: float = 3000.0
    machine_accel: float = 800.0     # mm/s²
    machine_jerk: float = 2000.0     # mm/s³
    corner_tol_mm: float = 0.2
    # M.1 parameters:
    machine_profile_id: Optional[str] = Field(
        default=None,
        description="Machine profile ID for predictive feed modeling"
    )
    # M.4 parameters:
    # POCKET-R7d: smoothing, target_stepover and adopt_overrides removed; none
    # changed the cut (extra="forbid" now refuses them with 422).
    session_override_factor: Optional[float] = Field(
        default=None,
        description="Session-only feed scale (Live Learn)"
    )
    # POCKET-R9b (open item 118, Ross's ruling): a learned factor may slow a cut;
    # it raises one above the request only when the request opts in.
    session_override_may_raise: bool = Field(
        default=False,
        description="Let a session_override_factor above 1.0 raise cut feeds above the request"
    )
    # POCKET-R9b (D27): checked against machine_profile_id's spindle.max_rpm when given.
    spindle_rpm: Optional[float] = Field(
        default=None, gt=0,
        description="Spindle speed in rpm (required on G-code requests, D26)"
    )


class PlanOut(BaseModel):
    """
    Response model for adaptive pocket toolpath planning.

    Attributes:
        moves: List of move dictionaries with keys:
               - code: G-code command ("G0", "G1", "G2", "G3")
               - x, y, z: Coordinates in mm
               - i, j: Arc offsets (G2/G3 only)
               - f: Feed rate in mm/min
               - meta: Metadata dict with slowdown factor (L.2/L.3)
        stats: Statistics dictionary with keys:
               - length_mm: Total toolpath length
               - area_mm2: Pocket area
               - time_s: Estimated machining time (classic or jerk-aware)
               - volume_mm3: Material removed
               - move_count: Number of moves
               - tight_segments: Count of tight radius segments (L.2)
               - trochoid_arcs: Count of trochoidal arcs (L.3)
        overlays: List of HUD overlay dictionaries for UI visualization:
                  - type: "tight_radius" | "slowdown" | "fillet"
                  - pos: [x, y] position in mm
                  - data: Additional metadata (radius, factor, etc.)

    Example:
        >>> result = plan(plan_in)
        >>> result.stats["length_mm"]
        547.3
    """
    moves: List[Dict[str, Any]]
    stats: Dict[str, Any]
    overlays: List[Dict[str, Any]]
    job_int: Optional[Dict[str, Any]] = None


class GcodeIn(PlanIn):
    """
    Request model for G-code export with post-processor awareness.

    Extends PlanIn with post-processor selection and adaptive feed overrides.

    Attributes:
        post_id: Post processor ID ("GRBL", "Mach4", "LinuxCNC", etc.)
                 If None, defaults to "GRBL"
        adaptive_feed_override: Runtime override of post profile adaptive feed settings
        job_name: Filename stem for NC file (safe chars only, A-Z, 0-9, underscore)
                 E.g., "pocket_test" → "pocket_test_grbl.nc"

    Example:
        >>> gcode_in = GcodeIn(
        ...     loops=[Loop(pts=[(0,0), (100,0), (100,60), (0,60)])],
        ...     tool_d=6.0,
        ...     post_id="GRBL",
        ...     adaptive_feed_override=AdaptiveFeedOverride(mode="inline_f")
        ... )
    """
    # POCKET-R6b (D2): a G-code request must say its plunge feed; no default.
    feed_z: float = Field(..., gt=0, description="Plunge feed in mm/min (required)", examples=[300.0])
    # POCKET-R9b (D26): the spindle speed is chosen by the request; no default.
    spindle_rpm: float = Field(..., gt=0, description="Spindle speed in rpm (required)", examples=[12000.0])
    post_id: Optional[str] = None
    adaptive_feed_override: Optional[AdaptiveFeedOverride] = None
    job_name: Optional[str] = Field(
        default=None,
        description="Filename stem for NC file (safe chars only)"
    )


class BatchExportIn(GcodeIn):
    """
    Request model for batch export with multiple adaptive feed modes.

    Extends GcodeIn with optional modes subset filter for exporting
    only specific adaptive feed variants instead of all three.

    Attributes:
        modes: Subset of adaptive feed modes to export
               Options: ["comment", "inline_f", "mcode"]
               If None or empty, defaults to all three modes
        job_name: Filename stem for ZIP and NC files (sanitized to safe chars)
                 E.g., "pocket_test" → "pocket_test_comment.nc"

    Example:
        >>> batch_in = BatchExportIn(
        ...     loops=[Loop(pts=[(0,0), (100,0), (100,60), (0,60)])],
        ...     tool_d=6.0,
        ...     modes=["comment", "inline_f"],  # Exclude mcode variant
        ...     job_name="test_pocket"
        ... )
    """
    modes: Optional[List[str]] = Field(
        default=None,
        description="Subset of modes to export (comment, inline_f, mcode)"
    )
    job_name: Optional[str] = Field(
        default=None,
        description="Filename stem for ZIP/NCs (safe chars only)"
    )


# Re-export all schemas for convenient import
__all__ = [
    "AdaptiveFeedOverride",
    "Loop",
    "PlanIn",
    "PlanOut",
    "GcodeIn",
    "BatchExportIn",
]
