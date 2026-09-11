"""
R7A.4 (INV-037 XFER-037-06, part): the assembled Flying V body program has exactly one
program end, and every operation block precedes it.

Before the fix, POST /api/cam/guitar/flying_v/body/gcode concatenated generator programs
that each end in M30 and appended another, so a controller stopped after the first block.
"""

import importlib
import re
import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.cam.flying_v import (
    generate_control_cavity_toolpath,
    generate_neck_pocket_toolpath,
    generate_pickup_cavity_toolpath,
    load_flying_v_spec,
)

_BLOCKS = {
    "control_cavity": "(=== CONTROL CAVITY ===)",
    "neck_pocket": "(=== NECK POCKET ===)",
    "pickup": "(=== PICKUP CAVITIES ===)",
}


def _code(line: str) -> str:
    return re.sub(r"\([^)]*\)", "", line.split(";", 1)[0]).strip().upper()


def _is_program_end(line: str) -> bool:
    return any(w in ("M2", "M02", "M30") for w in _code(line).split())


def _moves(lines):
    return [ln for ln in lines if re.match(r"^G0?[01]\b", _code(ln))]


@pytest.fixture
def client(monkeypatch):
    from app.auth.deps import get_current_principal
    from app.auth.principal import Principal
    from app.db.session import get_db
    from app.main import app

    # The package re-exports the APIRouter under the module's name; patch the module.
    body_gcode_router = importlib.import_module("app.routers.cam.guitar.body_gcode_router")
    monkeypatch.setattr(
        body_gcode_router, "_get_project_or_404",
        lambda project_id, principal, db: SimpleNamespace(name="R7A test"),
    )
    monkeypatch.setattr(body_gcode_router, "_parse_design_state_or_422", lambda project: object())
    app.dependency_overrides[get_current_principal] = lambda: Principal(
        user_id=str(uuid.uuid4()), roles={"user"}
    )
    app.dependency_overrides[get_db] = lambda: None
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.pop(get_current_principal, None)
        app.dependency_overrides.pop(get_db, None)


def _post(client, operations):
    resp = client.post(
        "/api/cam/guitar/flying_v/body/gcode",
        params={"project_id": str(uuid.uuid4()), "operations": operations},
    )
    assert resp.status_code == 200, resp.text
    return resp.text.splitlines()


@pytest.mark.parametrize("operations", ["all", "control_cavity", "neck_pocket", "pickup"])
def test_assembled_program_has_exactly_one_program_end(client, operations):
    lines = _post(client, operations)
    ends = [i for i, ln in enumerate(lines) if _is_program_end(ln)]
    assert len(ends) == 1, f"program ends at lines {[i + 1 for i in ends]}"


def test_every_operation_block_precedes_the_program_end(client):
    lines = _post(client, "all")
    end = next(i for i, ln in enumerate(lines) if _is_program_end(ln))

    positions = [lines.index(marker) for marker in _BLOCKS.values()]
    assert positions == sorted(positions)
    assert all(p < end for p in positions)
    # Nothing executable follows the program end.
    assert [ln for ln in lines[end + 1:] if _code(ln)] == []
    # Every move precedes it.
    assert _moves(lines[end:]) == []


def test_toolpath_moves_are_unchanged(client):
    spec = load_flying_v_spec("original_1958")
    expected = []
    for program in (
        generate_control_cavity_toolpath(spec),
        generate_neck_pocket_toolpath(spec),
        generate_pickup_cavity_toolpath(spec, pickup="both"),
    ):
        expected.extend(_moves(program.splitlines()))

    assert _moves(_post(client, "all")) == expected
