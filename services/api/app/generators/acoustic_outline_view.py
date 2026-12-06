"""SVG for an acoustic outline result.

The generator file is already over the size ceiling, so the drawing lives here.
A provisional or synthetic J-45 preview is labeled with its evidence class.
"""

from __future__ import annotations


def render_acoustic_svg(
    result,
    stroke_color: str,
    stroke_width: float,
    fill: str,
    include_soundhole: bool,
    include_centerline: bool,
) -> str:
    """Draw the outline. A provisional result carries a visible label."""
    if not result.points:
        return ""

    padding = 15
    min_x = result.bounding_box["min_x"] - padding
    min_y = result.bounding_box["min_y"] - padding
    width = result.width_mm + 2 * padding
    height = result.length_mm + 2 * padding

    path_data = f"M {result.points[0][0]},{result.points[0][1]}"
    for x_coord, y_coord in result.points[1:]:
        path_data += f" L {x_coord},{y_coord}"
    path_data += " Z"

    svg_parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{min_x} {min_y} {width} {height}" width="{width}mm" height="{height}mm">',
        f'  <path d="{path_data}" stroke="{stroke_color}" stroke-width="{stroke_width}" fill="{fill}" />',
    ]

    if include_soundhole and result.soundhole_center:
        cx, cy = result.soundhole_center
        radius = result.soundhole_diameter_mm / 2
        svg_parts.append(
            f'  <circle cx="{cx}" cy="{cy}" r="{radius}" stroke="{stroke_color}" stroke-width="{stroke_width}" fill="none" />'
        )

    if include_centerline:
        cx = result.centroid[0]
        svg_parts.append(
            f'  <line x1="{cx}" y1="{min_y + padding}" x2="{cx}" y2="{min_y + height - padding}" '
            f'stroke="#999999" stroke-width="0.25" stroke-dasharray="2,2" />'
        )

    if result.provisional:
        evidence = getattr(result, "evidence_class", None) or "provisional"
        svg_parts.append(
            f'  <text x="{min_x + padding}" y="{min_y + padding}" '
            f'fill="#a60" font-size="8" data-evidence="{evidence}">{evidence.upper()} - NOT FOR CAM</text>'
        )

    svg_parts.append("</svg>")
    return "\n".join(svg_parts)
