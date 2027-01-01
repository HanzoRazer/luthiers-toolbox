"""WO-NECK-IMPORT-1: relative imports that cannot resolve (ledger row 160).

routers/neck/gcode_router.py imported ``from ....generators.neck_headstock_config``
inside the POST /api/cam/guitar/{model_id}/neck/gcode handler. Four dots reach
above the ``app`` package, so the handler answered 500 once its readiness gate let
a request through. The line is removed; the module already imports both names.

The detector (tests/_import_scan.py) checks every relative import under
services/api/app: the dots stay inside ``app``, the target module exists on disk,
and each name is defined at the target's top level or is a submodule. A target
that uses ``import *`` or a module ``__getattr__`` cannot be checked and is listed
in INCONCLUSIVE, never passed. Absolute ``app.`` imports are not checked.

Every remaining hit is pinned by file path, the import text and a hit count (one
hit per unresolved name), with a reason naming ledger row 163. Any other hit is
red, and a pin that no longer matches is red, so a repaired import must remove its
pin. The neck handler's output once it can run is ledger row 162, a finding and
not a specification: no test here asserts that G-code.
"""

from __future__ import annotations

import collections
import dataclasses
import json
from types import SimpleNamespace

import pytest

import _import_scan as scan_mod  # noqa: E402 - bare import, as test_output_sweep imports _output_sweep

API = scan_mod.API
NECK_OUTPUT_ROW = 162
IMPORT_CLASS_ROW = 163

_R = "row 163: "
# Confirmed by running on 30269345 (D6): where each sits; "top" ones that fail to import say so.
PINNED = {
    ("app/analyzer/mass_frequency_tracker.py",
     "from .schemas import MassFrequencyHistory, MassFrequencyPrediction, ModeSlope, SessionRecord, TargetPrediction"):
        (5, _R + "module top; the module cannot import (ImportError)"),
    ("app/analyzer/session_store.py", "from .schemas import SessionRecord"):
        (1, _R + "module top; the module cannot import (ImportError)"),
    ("app/art_studio/inlay_router.py", "from ..util.dxf_compat import SUPPORTED_VERSIONS, validate_version"):
        (1, _R + "in try; name missing, feature silently off"),
    ("app/calculators/saw_adapters/bite_per_tooth_adapter.py",
     "from ...saw_lab.calculators.bite_per_tooth import compute_bite as _saw_lab_compute_bite"):
        (1, _R + "in try; module missing, feature silently off"),
    ("app/calculators/saw_adapters/rim_speed_adapter.py",
     "from ...saw_lab.calculators.rim_speed import compute_rim_speed as _saw_lab_rim_speed"):
        (1, _R + "in try; module missing, feature silently off"),
    ("app/cam/routers/export/__init__.py", "from ....routers.cam_dxf_adaptive_router import router as dxf_router"):
        (1, _R + "in try; module missing, router silently not mounted"),
    ("app/cam/routers/export/__init__.py", "from ....routers.cam_svg_v160_router import router as svg_router"):
        (1, _R + "in try; module missing, router silently not mounted"),
    ("app/cam/routers/fret_slots/__init__.py",
     "from ....routers.cam_fret_slots_export_router import router as export_router"):
        (1, _R + "in try; module missing, router silently not mounted"),
    ("app/cam/routers/fret_slots/__init__.py", "from ....routers.cam_fret_slots_router import router as preview_router"):
        (1, _R + "in try; module missing, router silently not mounted"),
    ("app/cam/routers/pipeline/__init__.py", "from ....routers.cam_pipeline_router import router as run_router"):
        (1, _R + "in try; module missing, router silently not mounted"),
    ("app/cam/routers/relief/__init__.py", "from ....routers.cam_relief_v160_router import router as preview_router"):
        (1, _R + "in try; module missing, router silently not mounted"),
    ("app/cam/routers/risk/__init__.py",
     "from ....routers.cam_risk_aggregate_router import router as aggregate_router"):
        (1, _R + "in try; module missing, router silently not mounted"),
    ("app/cam/routers/utility/settings_router.py", "from ....services.machine_store import MachineStore"):
        (3, _R + "in try (3 handlers); module missing; machine store belongs to consolidation"),
    ("app/cam/routers/utility/settings_router.py", "from ....services.post_store import PostStore"):
        (3, _R + "in try (3 handlers); module missing; post store belongs to consolidation"),
    ("app/cam_core/learn/live_learn_ingestor.py",
     "from ..feeds_speeds.core.learned_overrides import get_learned_overrides_store, LaneKey, OverrideSource"):
        (1, _R + "module top; the module cannot import (ModuleNotFoundError)"),
    ("app/rmos/__init__.py", "from .engines.registry import EngineVersion, get_engine_version, register_engine"):
        (3, _R + "in try; names missing, feature silently off"),
    ("app/rmos/__init__.py", "from .gates.policy import GatePolicy, ReplayGateResult, check_replay_gate"):
        (3, _R + "in try; names missing, feature silently off"),
    ("app/rmos/__init__.py",
     "from .runs import RunArtifact, RunAttachment, RunStatus, get_run, list_runs_filtered, persist_run, diff_runs"):
        (1, _R + "in try; module missing, feature silently off"),
    ("app/rmos/__init__.py", "from .runs.api_runs import router as runs_router"):
        (1, _R + "in try; module missing, feature silently off"),
    ("app/rmos/toolpaths.py", "from ..toolpath.vcarve_toolpath import generate_vcarve_path"):
        (1, _R + "in try; name missing, feature silently off"),
}

_STAR = "target neck_headstock_config re-exports with import *; names not checkable; module imports (run)"
INCONCLUSIVE = {
    ("app/calculators/unified_canvas.py",
     "from ..generators.neck_headstock_config import HeadstockStyle, NeckDimensions, generate_headstock_outline"):
        (3, _STAR),
    ("app/generators/neck_headstock_generator.py",
     "from .neck_headstock_config import NeckToolConfig as NeckToolConfig, NECK_TOOLS as NECK_TOOLS, "
     "HeadstockStyle as HeadstockStyle, NeckProfile as NeckProfile, NeckDimensions as NeckDimensions, "
     "NECK_PRESETS as NECK_PRESETS, generate_headstock_outline as generate_headstock_outline, "
     "generate_tuner_positions as generate_tuner_positions, "
     "generate_neck_profile_points as generate_neck_profile_points"):
        (9, _STAR),
    ("app/routers/neck/gcode_router.py",
     "from ...generators.neck_headstock_config import HeadstockStyle, NeckProfile, NeckDimensions, "
     "NECK_PRESETS, NECK_TOOLS"):
        (5, _STAR),
    ("app/routers/neck/guitar_models_router.py",
     "from ...generators.neck_headstock_config import HeadstockStyle, NeckDimensions, NECK_PRESETS, "
     "generate_headstock_outline as config_headstock_outline, "
     "generate_tuner_positions as config_tuner_positions"):
        (5, _STAR),
}


def _key(hit):
    return (hit[0].removeprefix("services/api/"), hit[1])


def unpinned(hits):
    """Hits beyond their pin: defects checked against PINNED, inconclusive against INCONCLUSIVE."""
    seen: collections.Counter = collections.Counter()
    out = []
    for hit in hits:
        pins = INCONCLUSIVE if hit[2] == "inconclusive" else PINNED
        key = _key(hit)
        seen[(pins is INCONCLUSIVE, key)] += 1
        if key not in pins or seen[(pins is INCONCLUSIVE, key)] > pins[key][0]:
            out.append(hit)
    return out


def _counts(hits, inconclusive):
    return collections.Counter(_key(h) for h in hits if (h[2] == "inconclusive") is inconclusive)


# T1 -------------------------------------------------------------------------


def test_neck_handler_gets_past_the_import(monkeypatch):
    """Gate and project lookup stubbed in-process; the handler returns a .nc file, not 500."""
    from app.routers.neck import gcode_router

    monkeypatch.setattr(gcode_router, "_readiness_gate", lambda key: None)
    monkeypatch.setattr(gcode_router, "_get_project_or_404", lambda *a: SimpleNamespace(name="p"))
    monkeypatch.setattr(gcode_router, "_parse_design_state_or_422", lambda project: {})
    route = next(r for r in gcode_router.guitar_neck_router.routes if r.path == "/{model_id}/neck/gcode")
    response = route.endpoint(model_id="les_paul", project_id="x", preset="gibson_50s", principal=None, db=None)
    assert response.media_type == "text/plain"
    assert response.headers["content-disposition"].endswith('.nc"')


# T2 -------------------------------------------------------------------------


def test_no_relative_import_fails_to_resolve_beyond_the_pins():
    assert unpinned(scan_mod.scan(scan_mod.app_files())) == []


def test_every_pin_still_matches_its_site():
    hits = scan_mod.scan(scan_mod.app_files())
    assert {k: v for k, v in _counts(hits, False).items()} == {k: v[0] for k, v in PINNED.items()}
    assert {k: v for k, v in _counts(hits, True).items()} == {k: v[0] for k, v in INCONCLUSIVE.items()}


# T3 -------------------------------------------------------------------------


def _gate_refuses(registry=None) -> bool:
    from app.cam.generator_readiness import GeneratorReadinessBlocked, require_generator_readiness

    try:
        require_generator_readiness("neck", registry)
    except GeneratorReadinessBlocked:
        return True
    return False


def _row(row_id):
    items = json.loads((API / "tests/pocket_open_items.json").read_text(encoding="utf-8"))["items"]
    return next(r for r in items if r["id"] == row_id)


def test_the_gate_refuses_while_the_neck_output_row_is_open():
    row = _row(NECK_OUTPUT_ROW)
    assert "neck" in row["item"] and row["closed"] is None
    assert _gate_refuses()


def test_a_record_that_permits_emission_turns_t3_red():
    from app.cam.generator_readiness import GENERATOR_READINESS, GeneratorReadiness

    opened = dict(GENERATOR_READINESS)
    opened["neck"] = dataclasses.replace(
        GENERATOR_READINESS["neck"], readiness=GeneratorReadiness.GOVERNED_BY_ASSET_AUTHORITY
    )
    assert not _gate_refuses(opened)


# T4 -------------------------------------------------------------------------

NECK = API / "app/routers/neck/gcode_router.py"
SETTINGS = API / "app/cam/routers/utility/settings_router.py"


@pytest.mark.parametrize(
    ("path", "line", "kind"),
    [
        (NECK, "from ....generators.neck_headstock_config import NECK_PRESETS", "above_top"),
        (NECK, "from ...no_such_module import thing", "no_module"),
        (NECK, "from ...generators.acoustic_body_generator import NoSuchName", "no_name"),
        (SETTINGS, "from ....services.post_store import PostStore", "no_module"),
    ],
)
def test_a_new_unresolvable_import_is_red(path, line, kind):
    source = path.read_text(encoding="utf-8") + f"\n\ndef _probe():\n    {line}\n"
    bad = unpinned(scan_mod.scan([path], overrides={path: source}))
    assert [(h[1], h[2]) for h in bad] == [(line, kind)]
