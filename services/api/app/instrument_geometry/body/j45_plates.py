"""Phase 2 J-45 top and back design outlines from Brunel v5.

The finished perimeter and the top soundhole are read from
``resolve_brunel_v5()``. Perimeter coordinates are not copied into a second
spec. Brace footprints stay unset until a recovered sheet is pinned by
SHA-256. Plate thickness, dome, grain, and material stay unset. A partial
record is not a complete profile and is not machining output. J-D6
clearance stays 0.0 mm on the unchanged mould reference.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from pathlib import Path

from ..datum import DatumContractError, DirectedTransform, FeatureRole, Frame, compose
from .j45_datum import (
    ResolvedPerimeter,
    ResolvedSoundhole,
    perimeter_bounds,
    sample_perimeter,
)
from .j45_v5 import (
    BRUNEL_V5_REVISION,
    arc_count,
    mold_cavity_reference,
    resolve_brunel_v5,
)

TOP_MEMBER_IDS = tuple(f"TB-{index}" for index in range(1, 9))
BACK_MEMBER_IDS = tuple(f"BB-{index}" for index in range(1, 5))
REVIEW_BANNER = "DESIGN REVIEW ONLY — NO MACHINING"
REVIEW_CHORD_MM = 0.5
_SPEC_NAME = "j45_brunel_v5_plate_design.json"
# No bracing sheet was recovered in this checkout. A populated footprint
# must name a pinned source hash; an empty set admits none.
PINNED_BRACE_SOURCE_SHA256: frozenset[str] = frozenset()
# hashlib.sha256(...).hexdigest() and the repository digest grammar.
_SHA256_DIGEST = re.compile(r"^[0-9a-f]{64}$")
# Documented registration residuals. Top uses the aperture; the back does not.
TOP_RESIDUAL_KEYS = (
    "neck_end_mm",
    "centreline_mm",
    "aperture_mm",
    "asymmetric_landmark_mm",
)
BACK_RESIDUAL_KEYS = (
    "neck_mm",
    "tail_mm",
    "centreline_mm",
    "asymmetric_handedness_mm",
)


@dataclass(frozen=True)
class PlateOutline:
    plate: str
    revision: str
    perimeter: ResolvedPerimeter
    soundhole: ResolvedSoundhole | None
    members: tuple[dict, ...]
    thickness_mm: None
    material: None
    grain: None
    dome: None
    complete: bool
    machining: str


@dataclass(frozen=True)
class PlatePair:
    top: PlateOutline
    back: PlateOutline


def _spec_path() -> Path:
    return Path(__file__).resolve().parents[1] / "specs" / _SPEC_NAME


def load_plate_design_record() -> dict:
    return json.loads(_spec_path().read_text(encoding="utf-8"))


def require_v5_revision(revision: str) -> None:
    if revision != BRUNEL_V5_REVISION:
        raise DatumContractError("bad_variant", "J-45 plates require brunel-2009-v5")


def refuse_inset_role(role: FeatureRole) -> None:
    if role is FeatureRole.INSET:
        raise DatumContractError("bad_variant", "inset is not the plate outline")


def require_handedness(frame: Frame) -> None:
    if frame.x_axis != "+X_bass" or frame.y_axis != "+Y_tail":
        raise DatumContractError("bad_frame", "plate handedness")


def require_single_unit_hop(hops: tuple[DirectedTransform, ...]) -> DirectedTransform:
    return compose(hops, "plate-unit-control")


def refuse_clockwise_area(signed_area: float) -> None:
    if signed_area <= 0.0:
        raise DatumContractError("mirrored_fixture", "winding is clockwise")


def refuse_mirrored_registration(mirrored: object) -> None:
    if mirrored is True:
        raise DatumContractError("mirrored_fixture", "registration is mirrored")


def _require_bool_flag(value: object, plate: str, field: str) -> bool:
    if value is True or value is False:
        return value
    raise DatumContractError("bad_variant", f"{plate} registration {field} is not a boolean")


def _require_sha256(value: object, plate: str) -> str:
    if not isinstance(value, str) or _SHA256_DIGEST.fullmatch(value) is None:
        raise DatumContractError("bad_variant", f"{plate} registration source_sha256 format")
    return value


def _is_numeric_residual(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _require_residuals(value: object, plate: str) -> None:
    if value is None:
        raise DatumContractError("bad_variant", f"{plate} registration residuals missing")
    if not isinstance(value, dict):
        raise DatumContractError("bad_variant", f"{plate} registration residuals_mm is not a mapping")
    expected = TOP_RESIDUAL_KEYS if plate == "top" else BACK_RESIDUAL_KEYS
    if set(value) != set(expected):
        raise DatumContractError("bad_variant", f"{plate} registration residuals_mm keys")
    for key in expected:
        if not _is_numeric_residual(value[key]):
            raise DatumContractError(
                "bad_variant", f"{plate} registration residuals_mm {key} is not numeric"
            )


def _registration_check(block: dict, plate: str) -> None:
    check = block.get("registration_check") or {}
    verified = _require_bool_flag(check.get("verified"), plate, "verified")
    mirrored = check.get("mirrored")
    # Unverified records leave mirrored unset. A verified claim needs a boolean.
    if verified is True or mirrored is not None:
        mirrored = _require_bool_flag(mirrored, plate, "mirrored")
    refuse_mirrored_registration(mirrored)
    if verified is not True:
        return
    _require_residuals(check.get("residuals_mm"), plate)
    digest = _require_sha256(check.get("source_sha256"), plate)
    if digest not in PINNED_BRACE_SOURCE_SHA256:
        raise DatumContractError(
            "bad_variant", f"{plate} registration source_sha256 is not pinned"
        )


def _members(block: dict, expected: tuple[str, ...]) -> tuple[dict, ...]:
    rows = tuple(block.get("members") or ())
    ids = tuple(row.get("id") for row in rows)
    if ids != expected:
        raise DatumContractError("bad_variant", "member roster")
    for row in rows:
        member_id = row.get("id")
        footprint = row.get("footprint_mm")
        if footprint is not None:
            if not row.get("evidence_locator") or not row.get("source_sha256"):
                raise DatumContractError("bad_variant", f"{member_id} missing provenance")
            if row.get("source_sha256") not in PINNED_BRACE_SOURCE_SHA256:
                raise DatumContractError("bad_variant", f"{member_id} source is not pinned")
        if row.get("section_mm") is not None:
            raise DatumContractError("bad_variant", f"{member_id} is not traced")
        if row.get("station_mm") is not None:
            raise DatumContractError("bad_variant", f"{member_id} station is not confirmed")
    return rows


def _unset_section(block: dict, plate: str) -> None:
    for key in (
        "thickness_mm",
        "material",
        "grain",
        "dome",
        "graduation",
        "bridge_plate_mm",
        "blank_allowance_mm",
        "binding_route",
    ):
        if block.get(key) is not None:
            raise DatumContractError("bad_variant", f"{plate} {key} is not verified")


def _outline(plate: str, resolved, block: dict, members: tuple[dict, ...]) -> PlateOutline:
    soundhole = resolved.soundhole if plate == "top" else None
    if plate == "back" and block.get("aperture") is not None:
        raise DatumContractError("bad_variant", "back must not inherit the top aperture")
    if plate == "top" and block.get("aperture") != "v5_soundhole":
        raise DatumContractError("bad_variant", "top aperture must be the v5 soundhole")
    return PlateOutline(
        plate=plate,
        revision=resolved.revision,
        perimeter=resolved.perimeter,
        soundhole=soundhole,
        members=members,
        thickness_mm=None,
        material=None,
        grain=None,
        dome=None,
        complete=False,
        machining="closed",
    )


def resolve_plate_pair(revision: str = BRUNEL_V5_REVISION) -> PlatePair:
    """Resolve independent top and back outlines from the v5 finished perimeter."""
    require_v5_revision(revision)
    record = load_plate_design_record()
    require_v5_revision(str(record.get("revision")))
    if record.get("complete") is True or record.get("status") == "complete":
        raise DatumContractError("bad_variant", "phase 2 plate record is partial")
    if record.get("includes_inset") is not False:
        raise DatumContractError("bad_variant", "plate outline is not the inset")
    if record.get("perimeter_role") != FeatureRole.FINISHED_OUTSIDE.value:
        raise DatumContractError("bad_variant", "plate outline must be the finished perimeter")
    refuse_inset_role(FeatureRole(record["perimeter_role"]))
    resolved = resolve_brunel_v5()
    require_v5_revision(resolved.revision)
    require_handedness(resolved.perimeter.frame)
    top_block = record["top"]
    back_block = record["back"]
    _registration_check(top_block, "top")
    _registration_check(back_block, "back")
    _unset_section(top_block, "top")
    _unset_section(back_block, "back")
    top = _outline("top", resolved, top_block, _members(top_block, TOP_MEMBER_IDS))
    back = _outline("back", resolved, back_block, _members(back_block, BACK_MEMBER_IDS))
    return PlatePair(top=top, back=back)


def plate_review_record(plate: PlateOutline) -> dict:
    bounds = perimeter_bounds(plate.perimeter)
    hole = None
    if plate.soundhole is not None:
        hole = {
            "center_mm": [plate.soundhole.center[0], plate.soundhole.center[1]],
            "diameter_mm": plate.soundhole.diameter,
        }
    return {
        "plate": plate.plate,
        "revision": plate.revision,
        "complete": plate.complete,
        "machining": plate.machining,
        "vertex_count": len(plate.perimeter.segments),
        "arc_count": sum(1 for segment in plate.perimeter.segments if abs(segment.bulge) > 1e-15),
        "vertices_mm": segment_records_from_plate(plate),
        "width_mm": bounds["max_x"] - bounds["min_x"],
        "length_mm": bounds["max_y"] - bounds["min_y"],
        "soundhole": hole,
        "members": [
            {"id": row["id"], "footprint_mm": row["footprint_mm"], "section_mm": row["section_mm"]}
            for row in plate.members
        ],
        "thickness_mm": plate.thickness_mm,
        "material": plate.material,
        "grain": plate.grain,
        "dome": plate.dome,
        "banner": REVIEW_BANNER,
    }


def segment_records_from_plate(plate: PlateOutline) -> list[dict[str, float]]:
    return [
        {"x_mm": segment.start[0], "y_mm": segment.start[1], "bulge": segment.bulge}
        for segment in plate.perimeter.segments
    ]


def unchanged_mould_clearance_mm() -> float:
    return float(mold_cavity_reference(resolve_brunel_v5())["clearance_mm"])


def design_review_svg(plate_name: str) -> str:
    """Annotated 2D overlay. Sampling is for review, not a design tolerance."""
    pair = resolve_plate_pair()
    if plate_name not in {"top", "back"}:
        raise DatumContractError("bad_variant", "plate must be top or back")
    plate = pair.top if plate_name == "top" else pair.back
    points = sample_perimeter(plate.perimeter, REVIEW_CHORD_MM)
    bounds = perimeter_bounds(plate.perimeter)
    pad = 20.0
    min_x = bounds["min_x"] - pad
    min_y = bounds["min_y"] - pad
    width = (bounds["max_x"] - bounds["min_x"]) + 2 * pad
    height = (bounds["max_y"] - bounds["min_y"]) + 2 * pad + 36.0
    path = " ".join(
        f"{'M' if index == 0 else 'L'} {x:.3f} {y:.3f}"
        for index, (x, y) in enumerate(points)
    )
    hole = ""
    if plate.soundhole is not None:
        cx, cy = plate.soundhole.center
        radius = plate.soundhole.diameter / 2.0
        hole = (
            f'<circle cx="{cx:.3f}" cy="{cy:.3f}" r="{radius:.3f}" '
            'fill="none" stroke="#1d4ed8" stroke-width="0.8"/>'
        )
    members = ", ".join(row["id"] for row in plate.members)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{min_x:.3f} {min_y:.3f} '
        f'{width:.3f} {height:.3f}">\n'
        f'  <rect x="{min_x:.3f}" y="{min_y:.3f}" width="{width:.3f}" height="{height:.3f}" fill="#fff"/>\n'
        f'  <text x="{min_x + 8:.3f}" y="{min_y + 14:.3f}" font-size="8" fill="#b91c1c">{REVIEW_BANNER}</text>\n'
        f'  <text x="{min_x + 8:.3f}" y="{min_y + 26:.3f}" font-size="7" fill="#111">'
        f'{plate.plate} · {plate.revision} · braces unset, source unrecovered: {members}</text>\n'
        f'  <g transform="translate(0 {36:.3f})">\n'
        f'    <path d="{path} Z" fill="none" stroke="#111" stroke-width="0.8"/>\n'
        f'    {hole}\n'
        f'  </g>\n'
        f'</svg>\n'
    )


def v5_master_counts() -> tuple[int, int]:
    resolved = resolve_brunel_v5()
    return len(resolved.perimeter.segments), arc_count(resolved)
