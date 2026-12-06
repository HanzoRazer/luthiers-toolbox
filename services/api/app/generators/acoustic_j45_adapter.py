"""Scoped J-45 outline adapter and the G-code evidence gate for the acoustic generator.

Kept out of ``acoustic_body_generator`` so that file stays under its size ceiling.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..instrument_geometry.body.j45_output import (
    EMITTABLE_J45_EVIDENCE,
    require_emittable_outline,
    scoped_outline_payload,
)

if TYPE_CHECKING:
    from .acoustic_body_generator import AcousticBodyGenerator, AcousticBodyResult


def scoped_j45_result(generator: "AcousticBodyGenerator") -> "AcousticBodyResult":
    """Use a resolved finished edge. Do not scale it or infer its soundhole."""
    from .acoustic_body_generator import AcousticBodyResult

    payload = scoped_outline_payload(generator.resolved_j45, generator.style.value, generator.scale)
    ref_specs = generator._get_reference_specs()
    return AcousticBodyResult(
        style=generator.style.value,
        width_mm=payload.width_mm,
        length_mm=payload.length_mm,
        points=list(payload.points),
        point_count=len(payload.points),
        centroid=payload.centroid,
        bounding_box=payload.bounding_box,
        scale_factor=1.0,
        soundhole_center=payload.soundhole_center,
        soundhole_diameter_mm=payload.soundhole_diameter_mm,
        depth_endblock_mm=ref_specs.depth_endblock_mm if ref_specs else 124.0,
        depth_neck_mm=ref_specs.depth_neck_mm if ref_specs else 105.0,
        notes=list(payload.notes),
        provisional=payload.evidence_class not in EMITTABLE_J45_EVIDENCE,
        evidence_class=payload.evidence_class.value,
    )


def emission_outline(generator: "AcousticBodyGenerator") -> "AcousticBodyResult":
    """The outline a G-code method may cut. Refuses synthetic and provisional J-45 input."""
    outline = generator.generate_outline()
    require_emittable_outline(outline.style, outline.provisional, outline.evidence_class)
    return outline
