"""
R7A.5 (INV-037 XFER-037-07): project seeding must not raise NameError.

model_seeding imported InstrumentProjectData only under TYPE_CHECKING but constructed it
at runtime, so create_design_state_from_model_id raised NameError for every model.
Seeded values come from MODEL_INFO (UNSOURCED); they are exploratory / UI defaults and
are not asserted here.
"""

import subprocess
import sys
from pathlib import Path

import pytest

from app.projects.model_seeding import create_design_state_from_model_id
from app.schemas.instrument_project import InstrumentProjectData

_NO_STRING_COUNT = pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason=(
        "MODEL_INFO has no 'string_count', so get_spec() raises KeyError, which the seeding "
        "fallback swallows into None. Fixing it needs a model value: out of R7A scope "
        "(dimensional stop rule), recorded for the lead."
    ),
)

SUPPORTED_MODEL_IDS = [
    "stratocaster", "telecaster", "les_paul", "dreadnought", "om_000", "j_45",
    "jazz_bass", "classical", "archtop", "prs",
    pytest.param("sg", marks=_NO_STRING_COUNT),
    "jumbo_j200", "ukulele", "gibson_l_00", "flying_v",
    pytest.param("es_335", marks=_NO_STRING_COUNT),
    "explorer", "firebird", "moderne",
]

_API_ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("model_id", SUPPORTED_MODEL_IDS)
def test_create_design_state_returns_state(model_id):
    state = create_design_state_from_model_id(model_id)
    assert isinstance(state, InstrumentProjectData)
    assert state.body_config is not None


def test_fresh_import_seeds_without_name_error():
    """Import the module first in a clean interpreter: no NameError, no circular import."""
    code = (
        "from app.projects.model_seeding import create_design_state_from_model_id as f\n"
        "for m in ('stratocaster', 'les_paul', 'explorer', 'dreadnought', 'flying_v'):\n"
        "    print(m, type(f(m)).__name__)\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code], cwd=_API_ROOT, capture_output=True, text=True, timeout=300
    )
    assert proc.returncode == 0, proc.stderr[-2000:]
    assert proc.stdout.split() == [
        "stratocaster", "InstrumentProjectData",
        "les_paul", "InstrumentProjectData",
        "explorer", "InstrumentProjectData",
        "dreadnought", "InstrumentProjectData",
        "flying_v", "InstrumentProjectData",
    ]
