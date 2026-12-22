"""
Dreadnought Model Stub

Wave 14 Guitar Model - Martin D-28 Style Dreadnought

Specifications:
- Scale Length: 645.16mm (25.4")
- Frets: 20
- Strings: 6
- Radius: 16" (406.4mm)
- Category: Acoustic Guitar

Body width and length are placeholders. They are listed, never seeded:
neither is a starting variant.
"""

from ..dimension_variant import variant
from ..neck.neck_profiles import InstrumentSpec

_PLACEHOLDER = "guitars/dreadnought.py stub body size; not a measured dreadnought"

MODEL_INFO = {
    "id": "dreadnought",
    "display_name": "Dreadnought Acoustic",
    "manufacturer": "Martin",
    "year_introduced": 1916,
    "scale_length_mm": 645.16,
    "fret_count": 20,
    "string_count": 6,
    "nut_width_mm": 44.5,
    "body_width_mm": [
        variant(400.0, "mm", "PLACEHOLDER", _PLACEHOLDER, False),
    ],
    "body_length_mm": [
        variant(510.0, "mm", "PLACEHOLDER", _PLACEHOLDER, False),
    ],
    "body_size_flag": "PLACEHOLDER",
    "radius_mm": 406.4,
    "category": "acoustic_guitar",
}


def get_spec() -> InstrumentSpec:
    """Get default InstrumentSpec for Dreadnought."""
    return InstrumentSpec(
        instrument_type="flat_top",
        scale_length_mm=645.16,
        fret_count=20,
        string_count=6,
        base_radius_mm=406.4,
    )
