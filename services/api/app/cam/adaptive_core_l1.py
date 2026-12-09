"""Adaptive Pocketing Engine - L.1 Robust Offsetting"""
import math
from typing import List, Tuple, Dict, Any, Optional, Literal
import pyclipper

from .pocket_links import LinkClearance, closed_from, lanes_from_rings, orient_for_cut, split_runs

from app.core.safety import safety_critical
from .planner_input_error import PlannerInputError  # POCKET-R7e

# =============================================================================
# VALIDATION CONSTANTS
# =============================================================================

# Clipper integer scaling factor (10,000× for 0.0001mm precision)
SCALE: float = 10_000.0

# Tool diameter bounds (mm)
MIN_TOOL_DIAMETER_MM: float = 0.5    # 0.5mm minimum tool size (micro end mills)
MAX_TOOL_DIAMETER_MM: float = 50.0   # 50mm maximum tool size (face mills)

# Stepover bounds (fraction of tool diameter)
MIN_STEPOVER: float = 0.3            # 30% minimum stepover (aggressive roughing)
MAX_STEPOVER: float = 0.7            # 70% maximum stepover (conservative finishing)

# Geometry validation
MIN_POLYGON_AREA_MM2: float = 0.5    # Degenerate polygon threshold (filter tiny rings)

# Arc tolerance used for ring outlines (POCKET-R2c). Clipper approximates a
# round join by chords whose vertices lie on the true arc, so every chord sits
# inside it, closer to the wall. Ring outlines use this fine tolerance and add
# the worst-case chord deviation to the offset distance (see _round_join_deviation).
# POCKET-R3b: 0.001 mm keeps that allowance near 0.002 mm, so the outermost ring
# clears 99.9% of the reachable area (0.005 mm left the U-shape at 99.893%).
OFFSET_ARC_TOL_MM: float = 0.001


def _round_join_deviation(delta_mm: float, arc_tol_mm: float) -> float:
    """Worst-case distance a Clipper 6.4 round-join chord falls inside its arc.

    ``ClipperOffset`` steps the arc by ``phi0 = 2*acos(1 - tol/delta)`` but uses
    ``max(round(a/phi0), 1)`` steps, so the last chord can span up to 1.5*phi0
    (a whole 90 degree corner when the tolerance is coarse). Its sagitta is
    ``delta*(1 - cos(0.75*phi0))``. One integer unit covers coordinate rounding.
    """
    if delta_mm <= 0:
        return 0.0
    tol = min(arc_tol_mm, delta_mm * 0.25)  # Clipper clamps the same way
    phi0 = 2.0 * math.acos(1.0 - tol / delta_mm)
    chord = min(1.5 * phi0, math.pi)
    return delta_mm * (1.0 - math.cos(chord / 2.0)) + 1.0 / SCALE

# =============================================================================
# COORDINATE SPACE CONVERSION
# =============================================================================

def _scale_up(paths: List[List[Tuple[float, float]]]) -> List[List[Tuple[int, int]]]:
    """Convert mm float coordinates to integer space for pyclipper."""
    out = []
    for path in paths:
        out.append([(int(round(x * SCALE)), int(round(y * SCALE))) for x, y in path])
    return out


def _scale_down(paths: List[List[Tuple[int, int]]]) -> List[List[Tuple[float, float]]]:
    """Convert integer coordinates back to mm float space."""
    out = []
    for path in paths:
        out.append([(x / SCALE, y / SCALE) for x, y in path])
    return out


# =============================================================================
# GEOMETRY UTILITY FUNCTIONS
# =============================================================================

def polygon_area(loop: List[Tuple[float, float]]) -> float:
    """Calculate polygon area using shoelace formula."""
    a = 0.0
    n = len(loop)
    for i in range(n):
        x1, y1 = loop[i]
        x2, y2 = loop[(i + 1) % n]
        a += x1 * y2 - x2 * y1
    return abs(a) / 2.0


# =============================================================================
# POLYGON ORIENTATION AND CLOSURE
# =============================================================================

def _close(path: List[Tuple[float, float]]) -> List[Tuple[float, float]]:
    """Ensure polygon is closed (first point equals last point)."""
    if not path:
        return path
    if path[0] != path[-1]:
        return path + [path[0]]
    return path

def _clean_and_orient(
    outer: List[Tuple[float, float]],
    islands: List[List[Tuple[float, float]]]
) -> Tuple[List[Tuple[float, float]], List[List[Tuple[float, float]]]]:
    """Ensure closed rings with proper orientation for pyclipper."""
    def signed_area(polygon: List[Tuple[float, float]]) -> float:
        """Calculate signed area (positive=CCW, negative=CW)"""
        s = 0.0
        for i in range(len(polygon)):
            x1, y1 = polygon[i]
            x2, y2 = polygon[(i + 1) % len(polygon)]
            s += x1 * y2 - x2 * y1
        return s / 2.0
    
    # Process outer boundary (make CCW)
    out = _close(outer)
    if signed_area(out) < 0:  # Currently CW, reverse to CCW
        out = out[::-1]
    
    # Process islands (make CW)
    holes = []
    for island in islands:
        h = _close(island)
        if signed_area(h) > 0:  # Currently CCW, reverse to CW
            h = h[::-1]
        holes.append(h)
    
    return out, holes


# =============================================================================
# BOOLEAN POLYGON OPERATIONS
# =============================================================================

def _difference(
    subject: List[List[Tuple[int, int]]],
    clip: List[List[Tuple[int, int]]]
) -> List[List[Tuple[int, int]]]:
    """Compute boolean difference: subject - clip (removes clip from subject)."""
    pc = pyclipper.Pyclipper()
    pc.AddPaths(subject, pyclipper.PT_SUBJECT, True)
    if clip:
        pc.AddPaths(clip, pyclipper.PT_CLIP, True)
    solution = pc.Execute(
        pyclipper.CT_DIFFERENCE,
        pyclipper.PFT_NONZERO,
        pyclipper.PFT_NONZERO
    )
    return solution

# =============================================================================
# ROBUST OFFSET STACK GENERATION
# =============================================================================

@safety_critical
def build_offset_stacks_robust(
    outer: List[Tuple[float, float]],
    islands: List[List[Tuple[float, float]]],
    tool_d: float,
    stepover: float,
    margin: float,
    join_type: int = pyclipper.JT_ROUND,
    end_type: int = pyclipper.ET_CLOSEDPOLYGON,
    arc_tolerance_mm: float = 0.2,
    miter_limit: float = 2.0,
) -> List[List[Tuple[float, float]]]:
    """Generate inward offset rings from outer boundary while avoiding islands.

    Every ring keeps at least ``tool_d/2 + margin`` from the boundary and from
    every island (POCKET-R2c). Round joins use ``min(arc_tolerance_mm,
    OFFSET_ARC_TOL_MM)``, and the offset distance includes the worst-case chord
    deviation, so no chord comes closer than that. A coarser ``arc_tolerance_mm``
    no longer coarsens ring outlines.
    """
    # Validate inputs (fail-safe)
    if tool_d <= 0:
        raise PlannerInputError(f"Tool diameter must be positive, got: {tool_d}")
    if not (0.0 < stepover <= 1.0):
        raise PlannerInputError(f"Stepover must be in range (0, 1], got: {stepover}")
    if margin < 0:
        raise PlannerInputError(f"Margin must be non-negative, got: {margin}")
    
    # Clean and orient polygons for pyclipper
    outer, islands = _clean_and_orient(outer, islands)
    
    # Check minimum area requirement
    if polygon_area(outer) < MIN_POLYGON_AREA_MM2:
        return []

    # Calculate step distances
    step = max(0.05, min(0.95, stepover)) * tool_d  # Clamp stepover to sane range
    clearance = tool_d / 2.0 + margin
    arc_tol = min(arc_tolerance_mm, OFFSET_ARC_TOL_MM)
    first_inset = clearance + _round_join_deviation(clearance, arc_tol)

    # Initialize pyclipper offset engine
    co = pyclipper.PyclipperOffset(miter_limit, arc_tol * SCALE)
    subj = _scale_up([outer])
    holes = _scale_up(islands)

    # Generate initial inset from outer boundary
    co.Clear()
    co.AddPaths(subj, join_type, end_type)
    inset = co.Execute(-first_inset * SCALE)  # Negative = inset (inward)
    if not inset:
        return []

    # Subtract islands (expanded outward by tool radius for clearance)
    # TODO: Island subtraction uses simple expansion which may not handle
    # complex island geometries correctly. First article verification required.
    import logging
    import warnings
    logger = logging.getLogger(__name__)

    logger.warning(
        "CAM SAFETY: Island subtraction not implemented. "
        "Toolpaths may cut through pocket islands. "
        "Verify manually before cutting. Gap ID: CCEX-GAP-ISLAND-01"
    )
    warnings.warn(
        "Island subtraction not implemented — manual verification required",
        UserWarning,
        stacklevel=2,
    )
    hole_expand = []
    if holes:
        # Islands keep the same clearance as the boundary: tool radius + margin.
        co_hole = pyclipper.PyclipperOffset(miter_limit, arc_tol * SCALE)
        co_hole.AddPaths(holes, join_type, end_type)
        hole_expand = co_hole.Execute(first_inset * SCALE)
        inset = _difference(inset, hole_expand)

    rings = []
    current = inset[:]

    # Iterate to generate successive inward offset rings
    while current:
        # Convert to mm and filter degenerate polygons
        mm_rings = _scale_down(current)
        mm_rings = [r for r in mm_rings if polygon_area(r) > MIN_POLYGON_AREA_MM2]
        if not mm_rings:
            break
        rings += mm_rings

        # Generate next inset
        co.Clear()
        co.AddPaths(current, join_type, end_type)
        nxt = co.Execute(-step * SCALE)

        # Subtract island clearance zones (same expansion every step)
        if hole_expand and nxt:
            nxt = _difference(nxt, hole_expand)

        # POCKET-R3c: specks too small to become rings cut nothing; keep what
        # this ring and the next level cannot reach as a region of its own.
        nxt = _drop_specks(nxt)
        current = nxt + _uncut_core(current, nxt, tool_d / 2.0, arc_tol, miter_limit)

    return rings


def _uncut_core(
    current: List[List[Tuple[int, int]]],
    nxt: List[List[Tuple[int, int]]],
    radius: float,
    arc_tol: float,
    miter_limit: float,
) -> List[List[Tuple[int, int]]]:
    """Parts of ``current`` that neither its own ring nor the next level reaches (POCKET-R3c).

    The ring on the outline of ``current`` cuts everything within the tool
    radius of it. The next level (``nxt``, ``current`` inset by one step) cuts
    its own region and everything within the tool radius of it. When the step
    is larger than the tool radius (stepover above 0.5), or ``nxt`` ends early,
    a core deeper than the radius and farther than the radius from ``nxt`` is
    left: a 60 x 15 pocket at stepover 0.7 kept an uncut ridge 2 mm wide down
    its centre. That core goes back into the loop as its own region, so its
    outline is cut too. It lies inside ``current``, so it keeps the clearance.
    """
    co = pyclipper.PyclipperOffset(miter_limit, arc_tol * SCALE)
    co.AddPaths(current, pyclipper.JT_ROUND, pyclipper.ET_CLOSEDPOLYGON)
    deep = co.Execute(-radius * SCALE)
    if not deep:
        return []
    if nxt:
        co.Clear()
        co.AddPaths(nxt, pyclipper.JT_ROUND, pyclipper.ET_CLOSEDPOLYGON)
        deep = _difference(deep, co.Execute(radius * SCALE))
    return _drop_specks(deep)


def _drop_specks(paths: List[List[Tuple[int, int]]]) -> List[List[Tuple[int, int]]]:
    """Drop outer contours too small to become rings (MIN_POLYGON_AREA_MM2).

    Hole contours (negative area: island clearance) are always kept, so a
    region never loses a hole it must avoid.
    """
    min_area = MIN_POLYGON_AREA_MM2 * SCALE * SCALE
    return [p for p in paths if pyclipper.Area(p) <= 0 or pyclipper.Area(p) > min_area]

# =============================================================================
# TOOLPATH LINKING STRATEGIES
# =============================================================================

def spiralize_linked(
    rings: List[List[Tuple[float, float]]],
    clear: Optional["LinkClearance"] = None,
) -> List[Optional[Tuple[float, float]]]:
    """Connect offset rings into one toolpath.

    POCKET-R2b: with ``clear``, a link is cut only if proven clear of the walls
    and islands; otherwise a BREAK (retract, rapid, plunge) is inserted.
    POCKET-R3: each ring is cut all the way round and ends where it started.
    """
    if not rings:
        return []
    
    from math import hypot
    
    path = []
    prev = None
    
    for ring in rings:
        if not ring:
            continue
        
        if prev is None:
            # First ring starts at index 0
            start_idx = 0
        else:
            # Pick closest vertex to previous endpoint
            start_idx = min(
                range(len(ring)),
                key=lambda i: hypot(ring[i][0] - prev[0], ring[i][1] - prev[1])
            )
        
        # Reorder ring to start at closest point, and close it (POCKET-R3)
        ordered = closed_from(ring, start_idx)
        if clear is not None:
            clear.link(path, ordered[0])
        path.extend(ordered)
        prev = ordered[-1]
    
    return path


# =============================================================================
# G-CODE MOVE GENERATION
# =============================================================================

@safety_critical
def to_toolpath(
    path_pts: List[Tuple[float, float]],
    feed_xy: float,
    z_rough: float,
    safe_z: float,
    lead_r: float = 0.0,  # noqa: vulture - reserved for future lead-in/lead-out arcs
    *,
    feed_z: float,
) -> List[Dict[str, Any]]:
    """Convert XY path points to G-code move sequence.

    POCKET-R6b (D2): plunges run at ``feed_z``, cuts at ``feed_xy``. ``feed_z``
    has no default, so no caller can fall back to plunging at the XY feed.
    """
    # Validate inputs (fail-safe)
    if feed_xy <= 0:
        raise PlannerInputError(f"Feed rate must be positive, got: {feed_xy}")
    if feed_z <= 0:
        raise PlannerInputError(f"Plunge feed must be positive, got: {feed_z}")
    if z_rough > 0:
        raise PlannerInputError(f"Cutting depth must be negative, got: {z_rough}")
    if safe_z < 0:
        raise PlannerInputError(f"Safe Z must be positive, got: {safe_z}")
    
    moves = []

    # POCKET-R2b: a BREAK (None) between points is a retract, rapid, plunge.
    for run in split_runs(path_pts or []):
        sx, sy = run[0]

        # Retract to safe height
        moves.append({"code": "G0", "z": safe_z})

        # Rapid to start XY
        moves.append({"code": "G0", "x": sx, "y": sy})

        # Plunge to cutting depth
        moves.append({"code": "G1", "z": z_rough, "f": feed_z})

        # Cutting moves
        for x, y in run[1:]:
            moves.append({"code": "G1", "x": x, "y": y, "f": feed_xy})
    
    # Final retract
    moves.append({"code": "G0", "z": safe_z})
    
    return moves


# =============================================================================
# MAIN PLANNING FUNCTION (L.1 ENTRY POINT)
# =============================================================================

@safety_critical
def plan_adaptive_l1(
    loops: List[List[Tuple[float, float]]],
    tool_d: float,
    stepover: float,
    stepdown: float,
    margin: float,
    strategy: Literal["Spiral", "Lanes"],
    smoothing_radius: float,
    *,
    climb: bool,
) -> List[Tuple[float, float]]:
    """Plan adaptive pocket toolpath with robust offsetting and island handling.

    POCKET-R7c: ``climb`` has no default; conventional (False) reverses every ring.
    """
    # Validate inputs (fail-safe)
    if not loops or len(loops[0]) < 3:
        raise PlannerInputError("At least one loop with 3+ vertices required")
    
    if not (MIN_TOOL_DIAMETER_MM <= tool_d <= MAX_TOOL_DIAMETER_MM):
        raise PlannerInputError(
            f"Tool diameter must be in range [{MIN_TOOL_DIAMETER_MM}, {MAX_TOOL_DIAMETER_MM}], "
            f"got: {tool_d}"
        )
    
    if not (MIN_STEPOVER <= stepover <= MAX_STEPOVER):
        raise PlannerInputError(
            f"Stepover must be in range [{MIN_STEPOVER}, {MAX_STEPOVER}], "
            f"got: {stepover}"
        )
    
    # Extract outer boundary and islands
    outer = loops[0]
    islands = loops[1:] if len(loops) > 1 else []
    
    # Validate pocket is large enough for tool
    outer_area = polygon_area(outer)
    if outer_area < MIN_POLYGON_AREA_MM2:
        raise PlannerInputError(f"Outer boundary area too small: {outer_area:.2f} mm²")
    
    # Generate offset rings with island subtraction
    rings = build_offset_stacks_robust(
        outer,
        islands,
        tool_d=tool_d,
        stepover=stepover,
        margin=margin,
        join_type=pyclipper.JT_ROUND,
        end_type=pyclipper.ET_CLOSEDPOLYGON,
        arc_tolerance_mm=max(0.05, min(1.0, smoothing_radius)),  # Clamp to sane range
        miter_limit=2.0,
    )
    
    if not rings:
        raise PlannerInputError("No valid offset rings generated (pocket too small or tool too large)")
    
    clear = LinkClearance(outer, islands, tool_d / 2.0 + margin)
    rings = orient_for_cut(rings, climb=climb)  # POCKET-R7c

    # Apply strategy: Spiral (continuous) or Lanes (discrete, shared with L.2)
    if strategy.lower().startswith("spiral"):
        path = spiralize_linked(rings, clear)
    else:
        path = lanes_from_rings(rings, clear)
    
    return path
