"""POCKET-R5b2: stale fence-baseline entries are gone, so a removed violation cannot return unseen.

fence_baseline.json listed 98 artifact-authority symbol violations; the scanner
finds 90. Under the count comparison (POCKET-R5b) each stale entry was an
allowance: the violation it named could come back and the gate would pass.
The 8 stale entries (two each in probe_service.py, gcode_router.py,
export_router.py and polygon_offset_router.py) are removed.

Each removed violation, put back through the real scanner, must fail both
gates that read the symbols baseline.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

from app.ci.boundary_imports.models import SymbolRef

API = Path(__file__).resolve().parents[1]
REPO = API.parents[1]
IMPORT_REASON = "Importing RunArtifact is restricted (use dicts or TYPE_CHECKING only)."
BUILD_REASON = "Direct RunArtifact() construction is restricted to runs_v2 store/schemas."

#: (file, line it had in the baseline, symbol, reason)
REMOVED = [
    ("app/cam/probe_service.py", 9, "RunArtifact", IMPORT_REASON),
    ("app/cam/probe_service.py", 27, "RunArtifact()", BUILD_REASON),
    ("app/routers/adaptive/gcode_router.py", 33, "RunArtifact", IMPORT_REASON),
    ("app/routers/adaptive/gcode_router.py", 116, "RunArtifact()", BUILD_REASON),
    ("app/routers/geometry/export_router.py", 47, "RunArtifact", IMPORT_REASON),
    ("app/routers/geometry/export_router.py", 270, "RunArtifact()", BUILD_REASON),
    ("app/routers/polygon_offset_router.py", 10, "RunArtifact", IMPORT_REASON),
    ("app/routers/polygon_offset_router.py", 160, "RunArtifact()", BUILD_REASON),
]
IDS = [f"{Path(f).stem}:{s}" for f, _, s, _ in REMOVED]


def _ref(rel, line, symbol, reason):
    return SymbolRef(file=API / rel, line=line, symbol=symbol, fence="artifact_authority", reason=reason)


@pytest.fixture
def in_api(monkeypatch):
    monkeypatch.chdir(API)


@pytest.mark.parametrize("removed", REMOVED, ids=IDS)
def test_boundary_imports_gate_fails_when_a_removed_violation_returns(in_api, monkeypatch, removed):
    from app.ci.boundary_imports import cli

    real = cli.check_boundaries

    def edited():
        imports, symbols = real()
        return imports, symbols + [_ref(*removed)]

    monkeypatch.setattr(cli, "check_boundaries", edited)
    monkeypatch.setattr(sys, "argv", ["boundary_imports", "--baseline", "app/ci/fence_baseline.json"])
    assert cli.main() == 2


@pytest.mark.parametrize("removed", REMOVED, ids=IDS)
def test_runartifact_gate_fails_when_a_removed_violation_returns(in_api, monkeypatch, removed):
    from app.ci.boundary_imports import fences

    spec = importlib.util.spec_from_file_location("_runartifact_gate", REPO / "ci/rmos/check_no_direct_runartifact.py")
    gate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gate)
    real = fences.check_artifact_authority
    target = (API / removed[0]).resolve()

    def edited(py_file, symbols, root):
        found = real(py_file, symbols, root)
        return found + [_ref(*removed)] if Path(py_file).resolve() == target else found

    monkeypatch.setattr(fences, "check_artifact_authority", edited)
    assert gate.main() == 2
