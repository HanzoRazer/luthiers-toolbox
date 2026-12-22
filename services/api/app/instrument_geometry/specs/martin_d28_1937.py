"""1937 Martin D-28 specifications.

Reconciled quantities are variant lists loaded from martin_d28_1937.json.
A reader that needs one value takes the starting variant. Side profiles,
back braces, top-brace thickness, and total length are unchanged.
"""

from __future__ import annotations

import json
from pathlib import Path

from ..dimension_variant import starting_value

_SPEC = json.loads(
    Path(__file__).with_name("martin_d28_1937.json").read_text(encoding="utf-8")
)
_DIMS = _SPEC["dimensions"]

# Side depth profile (distance from neck -> side depth).
# Raw measurements (excludes top/back/kerfing). Unchanged.
SIDE_PROFILE_RAW_IN = {
    float(station): depth for station, depth in _SPEC["side_profile_raw"].items()
}

# With kerfing (~0.25" added). Unchanged.
SIDE_PROFILE_WITH_KERFING_IN = {
    float(station): depth for station, depth in _SPEC["side_profile_with_kerfing"].items()
}


def to_mm(profile_dict):
    return {k * 25.4: v * 25.4 for k, v in profile_dict.items()}


SIDE_PROFILE_RAW_MM = to_mm(SIDE_PROFILE_RAW_IN)
SIDE_PROFILE_WITH_KERFING_MM = to_mm(SIDE_PROFILE_WITH_KERFING_IN)

# Back brace dimensions (width, depth in inches). Unchanged.
BACK_BRACES = {
    name: (brace["width"], brace["depth"])
    for name, brace in _SPEC["back_braces"].items()
}

# Top bracing. TOP_BRACE_THICKNESS_IN is unchanged; see the pocket ledger.
TOP_BRACE_THICKNESS_IN = _SPEC["top_bracing"]["thickness"]
X_BRACE_PATTERN = "scalloped"

# Reconciled quantities. Each is a variant list.
BODY_LENGTH = _DIMS["body_length"]
UPPER_BOUT = _DIMS["upper_bout_width"]
LOWER_BOUT = _DIMS["lower_bout_width"]
WAIST = _DIMS["waist_width"]
SCALE_LENGTH = _DIMS["scale_length"]
SOUNDHOLE_DIAMETER = _DIMS["soundhole_diameter"]
ROSETTE_RING_INNER = _DIMS["rosette_ring_inner"]
ROSETTE_RING_MIDDLE = _DIMS["rosette_ring_middle"]
ROSETTE_RING_OUTER = _DIMS["rosette_ring_outer"]
X_BRACE_FROM_NECK_END = _DIMS["x_brace_from_neck_end"]
X_BRACE_LEG_ANGLE_TO_CENTRELINE = _DIMS["x_brace_leg_angle_to_centreline"]
X_BRACE_WIDTH = _DIMS["x_brace_width"]
X_BRACE_FROM_SOUNDHOLE_EDGE = _DIMS["x_brace_from_soundhole_edge"]
FINGERBOARD_WIDTH_AT_NUT = _DIMS["fingerboard_width_at_nut"]
FINGERBOARD_WIDTH_AT_17_75 = _DIMS["fingerboard_width_at_17_75"]
FINGERBOARD_WIDTH_AT_FRET_12 = _DIMS["fingerboard_width_at_fret_12"]
BRIDGE_PIN_OUTER_TO_OUTER = _DIMS["bridge_pin_outer_to_outer"]
BRIDGE_PIN_PITCH = _DIMS["bridge_pin_pitch"]
PLATE_THICKNESS_DRAWN = _DIMS["plate_thickness_drawn"]
PLATE_THICKNESS_REF = _SPEC["plate_thickness_ref"]
X_BRACE_DISTANCE_CONVENTION = _SPEC["x_brace_distance_convention"]

# Unchanged. 004K's reading conflicts with the DXF rim length.
TOTAL_LENGTH = _DIMS["total_length"]


def starting_dimension(name: str) -> float:
    """Starting value of a reconciled D-28 quantity."""
    return starting_value(_DIMS[name], name)
