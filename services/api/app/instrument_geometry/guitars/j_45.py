"""
J-45 Model Stub

Wave 14 Guitar Model - Gibson J-45

Specifications:
- Scale Length: 628.65mm (24.75")
- Frets: 20
- Strings: 6
- Radius: 12" (304.8mm)
- Category: Acoustic Guitar

Body width and length are read from gibson_j45_brunel_v5. The earlier stub
sizes stay as non-starting variants. Plate thickness is the shared flat-top
entry, not a copy.
"""

from ..body.j45_v5 import MOULD_CAVITY_LENGTH_MM, MOULD_CAVITY_WIDTH_MM
from ..dimension_variant import variant
from ..flat_top_thickness import SHARED_ID
from ..neck.neck_profiles import InstrumentSpec

_V5 = "gibson_j45_brunel_v5 (resolve_brunel_v5)"
_STUB = "guitars/j_45.py stub body size; origin not traced"

MODEL_INFO = {
    "id": "j_45",
    "display_name": "Gibson J-45",
    "manufacturer": "Gibson",
    "year_introduced": 1942,
    "scale_length_mm": 628.65,
    "fret_count": 20,
    "string_count": 6,
    "nut_width_mm": 43.8,
    "body_width_mm": [
        variant(MOULD_CAVITY_WIDTH_MM, "mm", "DERIVED", _V5, True),
        variant(410.0, "mm", "UNKNOWN", _STUB, False),
    ],
    "body_length_mm": [
        variant(MOULD_CAVITY_LENGTH_MM, "mm", "DERIVED", _V5, True),
        variant(510.0, "mm", "UNKNOWN", _STUB, False),
    ],
    "plate_thickness_ref": SHARED_ID,
    "radius_mm": 304.8,
    "category": "acoustic_guitar",
}


def get_spec() -> InstrumentSpec:
    """Get default InstrumentSpec for J-45."""
    return InstrumentSpec(
        instrument_type="flat_top",
        scale_length_mm=628.65,
        fret_count=20,
        string_count=6,
        base_radius_mm=304.8,
    )
