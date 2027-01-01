"""
Binding Channel Toolpath Generator

Generates G-code for routing binding channels around guitar bodies.
The binding channel is a rabbeted edge that accepts decorative binding strips.

Resolves:
- OM-GAP-03: No binding geometry backend
- OM-GAP-04: No purfling channel CAM module
- OM-PURF-01: No binding channel CAM module
- BEN-GAP-01: No binding channel routing CAM
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import List, Optional, Tuple, Dict, Any

from app.core.safety import safety_critical
from .offset_geometry import generate_binding_offset, generate_dual_offset_paths
from app.util.gcode.comment import gcode_comment

Pt = Tuple[float, float]


@dataclass
class BindingConfig:
    """Configuration for binding channel routing."""

    # Channel dimensions
    channel_width_mm: float = 1.5  # Width of binding strip
    channel_depth_mm: float = 2.0  # Depth of rabbet

    # Tool parameters
    tool_diameter_mm: float = 3.175  # 1/8" straight bit
    tool_flute_length_mm: float = 10.0

    # Cut parameters
    stepdown_mm: float = 1.0  # Depth per pass
    stepover_pct: float = 40.0  # For multi-pass width

    # Feed rates (mm/min)
    feed_rate_xy: float = 1000.0
    feed_rate_z: float = 300.0
    plunge_rate: float = 200.0

    # Safety
    safe_z_mm: float = 5.0
    retract_z_mm: float = 2.0

    # Direction (climb preferred for clean edge)
    climb_milling: bool = True

    # Multi-pass for wide channels
    auto_multi_pass: bool = True  # Auto-detect if channel > tool diameter


@dataclass
class BindingResult:
    """Result of binding channel generation."""

    gcode: str
    toolpath_points: List[Dict[str, Any]]
    total_length_mm: float
    estimated_time_seconds: float
    pass_count: int
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "gcode": self.gcode,
            "toolpath_points": self.toolpath_points,
            "total_length_mm": self.total_length_mm,
            "estimated_time_seconds": self.estimated_time_seconds,
            "pass_count": self.pass_count,
            "warnings": self.warnings,
        }


class BindingChannel:
    """
    Binding channel toolpath generator.

    Routes a rabbeted channel around the body perimeter to accept
    binding strips. Supports multi-pass depth and multi-pass width
    for channels wider than the tool diameter.
    """

    def __init__(
        self,
        outline: List[Pt],
        config: Optional[BindingConfig] = None,
    ):
        """
        Initialize binding channel generator.

        Args:
            outline: Body outline polygon (closed)
            config: Channel configuration
        """
        self.outline = outline
        self.config = config or BindingConfig()
        self._warnings: List[str] = []

    @safety_critical
    def generate(self) -> BindingResult:
        """
        Generate binding channel toolpath.

        Returns:
            BindingResult with G-code and metadata
        """
        self._warnings = []

        # Validate
        if len(self.outline) < 3:
            self._warnings.append("Outline has fewer than 3 points")
            return self._empty_result()

        # Check if multi-pass width is needed
        needs_multi_pass_width = (
            self.config.auto_multi_pass and
            self.config.channel_width_mm > self.config.tool_diameter_mm
        )

        if needs_multi_pass_width:
            # Generate dual offset paths
            outer_path, inner_path = generate_dual_offset_paths(
                self.outline,
                self.config.channel_width_mm,
                self.config.tool_diameter_mm,
            )
            paths = [p for p in [outer_path, inner_path] if p]
        else:
            # Single centerline path
            path = generate_binding_offset(
                self.outline,
                self.config.channel_width_mm,
                self.config.tool_diameter_mm,
            )
            paths = [path] if path else []

        if not paths:
            self._warnings.append("Failed to generate offset paths")
            return self._empty_result()

        # Calculate depth passes
        depth_passes = self._calculate_depth_passes()

        # Generate G-code
        gcode_lines = self._generate_gcode(paths, depth_passes)

        # Calculate metrics
        toolpath_points = self._extract_toolpath_points(gcode_lines)
        total_length = self._calculate_total_length(toolpath_points)
        estimated_time = self._estimate_time(total_length, len(depth_passes), len(paths))

        return BindingResult(
            gcode="\n".join(gcode_lines),
            toolpath_points=toolpath_points,
            total_length_mm=round(total_length, 2),
            estimated_time_seconds=round(estimated_time, 1),
            pass_count=len(depth_passes) * len(paths),
            warnings=self._warnings,
        )

    @safety_critical
    def generate_gcode(self) -> str:
        """Generate G-code string (convenience method)."""
        return self.generate().gcode

    def _calculate_depth_passes(self) -> List[float]:
        """Calculate Z depths for each pass."""
        passes = []
        current_depth = 0.0

        while current_depth < self.config.channel_depth_mm:
            current_depth += self.config.stepdown_mm
            if current_depth > self.config.channel_depth_mm:
                current_depth = self.config.channel_depth_mm
            passes.append(-current_depth)

        return passes

    @safety_critical
    def _generate_gcode(
        self,
        paths: List[List[Pt]],
        depth_passes: List[float],
    ) -> List[str]:
        """Generate complete G-code program."""
        lines = []

        # Header
        lines.append("(Binding Channel Toolpath)")
        lines.append(gcode_comment(f"Channel: {self.config.channel_width_mm}mm W x {self.config.channel_depth_mm}mm D"))
        lines.append(gcode_comment(f"Tool: {self.config.tool_diameter_mm}mm straight bit"))
        lines.append(gcode_comment(f"Passes: {len(depth_passes)} depth x {len(paths)} width"))
        lines.append("")

        # Setup
        lines.append("G21 (Units: mm)")
        lines.append("G90 (Absolute positioning)")
        lines.append("G17 (XY plane)")
        lines.append(f"G0 Z{self.config.safe_z_mm:.3f} (Safe height)")
        lines.append("M3 S18000 (Spindle on)")
        lines.append("")

        pass_num = 0
        for path_idx, path in enumerate(paths):
            path_label = "outer" if path_idx == 0 else "inner"

            # Reverse for conventional if not climb
            if not self.config.climb_milling:
                path = list(reversed(path))

            for depth_idx, z_depth in enumerate(depth_passes):
                pass_num += 1
                lines.append(gcode_comment(f"Pass {pass_num}: {path_label} path, Z={z_depth:.3f}"))

                # Rapid to start
                start = path[0]
                lines.append(f"G0 X{start[0]:.3f} Y{start[1]:.3f}")
                lines.append(f"G0 Z{self.config.retract_z_mm:.3f}")

                # Plunge
                lines.append(f"G1 Z{z_depth:.3f} F{self.config.plunge_rate:.0f}")

                # Cut around path
                for pt in path[1:]:
                    lines.append(
                        f"G1 X{pt[0]:.3f} Y{pt[1]:.3f} F{self.config.feed_rate_xy:.0f}"
                    )

                # Close path
                lines.append(
                    f"G1 X{start[0]:.3f} Y{start[1]:.3f} F{self.config.feed_rate_xy:.0f}"
                )

                # Retract
                lines.append(f"G0 Z{self.config.safe_z_mm:.3f}")
                lines.append("")

        # Footer
        lines.append("M5 (Spindle off)")
        lines.append("G0 Z{:.3f} (Final retract)".format(self.config.safe_z_mm))
        lines.append("M30 (Program end)")

        return lines

    def _extract_toolpath_points(self, gcode_lines: List[str]) -> List[Dict[str, Any]]:
        """Extract toolpath points for visualization."""
        points = []
        current = {"x": 0.0, "y": 0.0, "z": 0.0}

        for line in gcode_lines:
            if line.startswith("G0") or line.startswith("G1"):
                point = dict(current)
                point["rapid"] = line.startswith("G0")

                for part in line.split():
                    if part.startswith("X"):
                        point["x"] = float(part[1:])
                        current["x"] = point["x"]
                    elif part.startswith("Y"):
                        point["y"] = float(part[1:])
                        current["y"] = point["y"]
                    elif part.startswith("Z"):
                        point["z"] = float(part[1:])
                        current["z"] = point["z"]

                points.append(point)

        return points

    def _calculate_total_length(self, points: List[Dict[str, Any]]) -> float:
        """Calculate total toolpath length."""
        if len(points) < 2:
            return 0.0

        length = 0.0
        for i in range(1, len(points)):
            p1 = points[i - 1]
            p2 = points[i]
            dx = p2.get("x", 0) - p1.get("x", 0)
            dy = p2.get("y", 0) - p1.get("y", 0)
            dz = p2.get("z", 0) - p1.get("z", 0)
            length += (dx**2 + dy**2 + dz**2) ** 0.5

        return length

    def _estimate_time(
        self,
        total_length: float,
        depth_passes: int,
        width_passes: int,
    ) -> float:
        """Estimate machining time in seconds."""
        if total_length <= 0:
            return 0.0

        # Time for cutting moves
        cut_time = (total_length / self.config.feed_rate_xy) * 60.0

        # Add time for plunges
        plunge_time = (
            self.config.channel_depth_mm *
            depth_passes *
            width_passes /
            self.config.plunge_rate
        ) * 60.0

        # Add overhead for rapids, accelerations
        total_time = (cut_time + plunge_time) * 1.2

        return total_time

    def _empty_result(self) -> BindingResult:
        """Return empty result for error cases."""
        return BindingResult(
            gcode="",
            toolpath_points=[],
            total_length_mm=0.0,
            estimated_time_seconds=0.0,
            pass_count=0,
            warnings=self._warnings,
        )
