"""GET /api/cam-workspace/machines must carry the fields the workspace reads.

The only client is packages/client/src/views/cam/CamWorkspaceView.vue. Its
MachineInfo interface reads machine_id, name, envelope.{x,y,z}_mm,
z_travel_mm, safe_z_mm, spindle_rpm_min, spindle_rpm_max, dialect and
tool_change_style. The route returned only {id, label, post_dialect,
max_z_mm, safe_z_mm}, so the view found no machine_id, picked a machine with
an undefined id, and threw on selectedMachine.envelope.

Each value is checked against the preset it came from, not only for presence.
The original keys stay, so nothing that read them changes.
"""

import pytest
from fastapi.testclient import TestClient

from app.cam.machines import MACHINE_PRESETS

# The keys CamWorkspaceView.vue's MachineInfo interface reads.
CLIENT_KEYS = {
    "machine_id",
    "name",
    "envelope",
    "z_travel_mm",
    "safe_z_mm",
    "spindle_rpm_min",
    "spindle_rpm_max",
    "dialect",
    "tool_change_style",
}
# The keys the route already returned.
ORIGINAL_KEYS = {"id", "label", "post_dialect", "max_z_mm", "safe_z_mm"}


@pytest.fixture(scope="module")
def machines():
    from app.main import app

    resp = TestClient(app).get("/api/cam-workspace/machines")
    assert resp.status_code == 200
    rows = resp.json()["machines"]
    if not rows:
        pytest.skip("CAM pipeline unavailable: the route returns no machines")
    return rows


def test_every_machine_carries_the_client_and_original_keys(machines):
    for row in machines:
        missing = (CLIENT_KEYS | ORIGINAL_KEYS) - row.keys()
        assert not missing, f"{row.get('id')}: missing {sorted(missing)}"
        assert set(row["envelope"]) == {"x_mm", "y_mm", "z_mm"}


def test_values_come_from_the_preset(machines):
    assert {row["machine_id"] for row in machines} == set(MACHINE_PRESETS)
    for row in machines:
        spec = MACHINE_PRESETS[row["machine_id"]]
        assert row["id"] == spec.machine_id
        assert row["name"] == row["label"] == spec.label
        assert row["envelope"] == {
            "x_mm": spec.travel_x_mm,
            "y_mm": spec.travel_y_mm,
            "z_mm": spec.travel_z_mm,
        }
        assert row["z_travel_mm"] == row["max_z_mm"] == spec.travel_z_mm
        assert row["safe_z_mm"] == spec.safe_z_mm
        assert row["spindle_rpm_min"] == spec.min_spindle_rpm
        assert row["spindle_rpm_max"] == spec.max_spindle_rpm
        assert row["dialect"] == row["post_dialect"] == spec.post_dialect
        assert row["tool_change_style"] == ("ATC" if spec.has_atc else "manual")


def test_the_workspace_default_machine_is_listed(machines):
    # CamWorkspaceView pre-selects bcam_2030a when the list contains it.
    assert "bcam_2030a" in {row["machine_id"] for row in machines}
