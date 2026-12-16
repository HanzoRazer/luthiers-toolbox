"""WO-J45-CUT-J4: the body program uses the v5 outline and still does not emit it.

The stored candidate is the 1/8 inch inset. ``FeatureRole.INSET`` is read in
production only by ``j45_datum._require_authority``, which refuses it before
building a segment. The Brunel finished perimeter and its project copy stay
``FINISHED_OUTSIDE``. The legacy chord outline remains the unscoped preview
and ``from_style("j45")`` without ``resolved_j45``. Preview writes no program,
and emission of that provisional outline is refused. The routes and
``BodyGenerator`` use v5 and still refuse emission. No cut reaches the inset.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import re
from pathlib import Path

import pytest

from app.cam.generator_readiness import GENERATOR_READINESS, GeneratorReadiness
from app.cam.planner_input_error import PlannerInputError
from app.generators.acoustic_body_generator import AcousticBodyGenerator
from app.generators.acoustic_contour_offset import require_v5_neck_start
from app.generators.body_generator import BodyGenerator
from app.instrument_geometry.body.j45_datum import resolve_j45, stored_j45_perimeter_candidate
from app.instrument_geometry.body.j45_output import EMITTABLE_J45_EVIDENCE
from app.instrument_geometry.body.j45_v5 import MOULD_CAVITY_LENGTH_MM, MOULD_CAVITY_WIDTH_MM, resolve_brunel_v5
from app.instrument_geometry.datum import (
    DatumContractError,
    EvidenceClass,
    FeatureRole,
    Frame,
    LinearUnits,
    translation,
)
from app.routers.cam.guitar.acoustic_cam_router import (
    AcousticBodyStyle,
    MachineSettings,
    _create_generator,
)

REPO = Path(__file__).resolve().parents[3]
J45_BODY = "/api/cam/guitar/acoustic/j45/body/gcode"
PROFILE = "GRBL_3018_Default"
WORD = re.compile(r"([XY])(-?\d+(?:\.\d+)?)")
XY_LINE = re.compile(r"^G[0-3]\b.*[XY]")
BASE_XY = REPO / "services/api/tests/cam/fixtures/acoustic/non_j45_xy_749ca55c.json"
UNFRAMED = ("dreadnought", "jumbo", "om_000", "oo", "parlor", "classical", "gibson_l_00")


def _items() -> dict:
    payload = json.loads((REPO / "services/api/tests/pocket_open_items.json").read_text(encoding="utf-8"))
    return {item["id"]: item for item in payload["items"]}


def _first_xy(program: str) -> tuple[float, float]:
    for line in program.splitlines():
        if not line.startswith("G0 X"):
            continue
        words = {axis: float(value) for axis, value in WORD.findall(line)}
        if "X" in words and "Y" in words:
            return words["X"], words["Y"]
    raise AssertionError("no plunge move")


@pytest.fixture
def readiness_lifted(monkeypatch):
    module = importlib.import_module("app.routers.cam.guitar.acoustic_cam_router")
    monkeypatch.setattr(module, "_readiness_gate", lambda route_key: None)


@pytest.fixture
def emission_allowed(monkeypatch):
    """The test may write a program. Production evidence stays empty."""
    adapter = importlib.import_module("app.generators.acoustic_j45_adapter")
    monkeypatch.setattr(adapter, "require_emittable_outline", lambda *args, **kwargs: None)


def test_emission_stays_closed():
    assert EMITTABLE_J45_EVIDENCE == frozenset()
    assert GENERATOR_READINESS["acoustic_body"].readiness is GeneratorReadiness.BLOCKED


def test_j45_request_reaches_emission_with_the_v5_perimeter(client, readiness_lifted, monkeypatch):
    adapter = importlib.import_module("app.generators.acoustic_j45_adapter")
    seen = {}
    real = adapter.emission_outline

    def capture(generator):
        outline = generator.generate_outline()
        seen["size"] = (outline.width_mm, outline.length_mm)
        return real(generator)

    monkeypatch.setattr(adapter, "emission_outline", capture)
    response = client.post(
        J45_BODY,
        params={"download": "false"},
        json={"cut_direction": "climb", "machine": {"spindle_rpm": 12000}},
    )
    assert response.status_code == 422, response.text
    assert response.json()["detail"]["datum_code"] == "provisional_evidence"
    assert seen["size"] == pytest.approx((MOULD_CAVITY_WIDTH_MM, MOULD_CAVITY_LENGTH_MM), abs=0.001)

    dreadnought = _create_generator(
        AcousticBodyStyle.DREADNOUGHT, 1.0, MachineSettings(spindle_rpm=12000),
    )
    assert dreadnought.resolved_j45 is None
    assert dreadnought.generate_outline().width_mm != pytest.approx(MOULD_CAVITY_WIDTH_MM, abs=1.0)


def test_body_generator_j45_uses_v5_and_other_styles_do_not():
    j45 = BodyGenerator.for_model("j45")
    outline = j45.delegate.generate_outline()
    assert outline.width_mm == pytest.approx(MOULD_CAVITY_WIDTH_MM, abs=0.001)
    assert outline.length_mm == pytest.approx(MOULD_CAVITY_LENGTH_MM, abs=0.001)
    assert BodyGenerator.for_model("jumbo").delegate.resolved_j45 is None


def test_stored_candidate_is_the_inset_and_no_cut_can_resolve_it():
    from app.instrument_geometry.body.j45_datum import J45SoundholeSource

    candidate = stored_j45_perimeter_candidate()
    assert candidate.role is FeatureRole.INSET
    assert candidate.evidence_class is EvidenceClass.SOURCE_CANDIDATE
    xs = [vertex.x for vertex in candidate.vertices]
    ys = [vertex.y for vertex in candidate.vertices]
    assert max(xs) - min(xs) == pytest.approx(398.47, abs=0.1)
    assert max(ys) - min(ys) == pytest.approx(504.82, abs=0.1)
    design = Frame("design", LinearUnits.MILLIMETRE, "neck_end_centerline", "+X", "+Y_tail")
    hole = J45SoundholeSource(
        variant=candidate.variant,
        revision=candidate.revision,
        locator=candidate.locator,
        frame=candidate.frame,
        role=FeatureRole.SOUNDHOLE,
        evidence_class=EvidenceClass.SYNTHETIC,
        center_x=12.0,
        center_y=5.0,
        diameter=4.0,
        authority_id="test",
        calibration=None,
    )
    with pytest.raises(DatumContractError) as caught:
        resolve_j45(candidate, hole, (translation(candidate.frame, design, 0.0, 0.0, "to-datum"),))
    assert caught.value.code == "inset_substitution"


@pytest.mark.parametrize("direction", ["climb", "conventional"])
@pytest.mark.parametrize("tool_diameter_mm", [6.35, 2.0])
def test_j45_programs_start_at_the_neck_end_tool_centre(
    direction, tool_diameter_mm, emission_allowed,
):
    generator = AcousticBodyGenerator.from_style(
        "j45", resolved_j45=resolve_brunel_v5(), spindle_rpm=12000,
    )
    outside = generator.generate_perimeter_gcode(
        tool_diameter_mm=tool_diameter_mm, cut_direction=direction,
    )
    inside = generator.generate_binding_channel_gcode(
        tool_diameter_mm=tool_diameter_mm, cut_direction=direction,
    )
    radius = tool_diameter_mm / 2
    assert _first_xy(outside) == pytest.approx((0.0, -radius), abs=1e-6)
    assert _first_xy(inside) == pytest.approx((0.0, radius), abs=1e-6)


def test_a_v5_ring_that_misses_the_neck_centre_is_refused(emission_allowed, monkeypatch):
    ring = [(10.0, 10.0), (30.0, 10.0), (20.0, 30.0)]
    with pytest.raises(DatumContractError) as direct:
        require_v5_neck_start(ring, 3.175)
    assert direct.value.code == "neck_start"
    monkeypatch.setattr(
        "app.generators.acoustic_contour_offset.offset_closed_contour",
        lambda points, distance: list(ring),
    )
    generator = AcousticBodyGenerator.from_style(
        "j45", resolved_j45=resolve_brunel_v5(), spindle_rpm=12000,
    )
    with pytest.raises(DatumContractError) as caught:
        generator.generate_perimeter_gcode(cut_direction="climb")
    assert caught.value.code == "neck_start"


def _xy_record(program: str) -> dict:
    moves = [line for line in program.splitlines() if XY_LINE.search(line)]
    return {
        "count": len(moves),
        "sha256": hashlib.sha256("\n".join(moves).encode()).hexdigest(),
        "first": moves[0],
    }


@pytest.mark.parametrize("style", UNFRAMED)
def test_unframed_styles_match_the_base_xy_moves(style):
    """Motion lines captured from 749ca55c, before this PR translated those outlines."""
    fixture = json.loads(BASE_XY.read_text(encoding="utf-8"))
    assert fixture["base"].startswith("749ca55c")
    generator = AcousticBodyGenerator.from_style(style, spindle_rpm=12000)
    produced = {
        "perimeter_climb": _xy_record(generator.generate_perimeter_gcode(cut_direction="climb")),
        "perimeter_conventional": _xy_record(generator.generate_perimeter_gcode(cut_direction="conventional")),
        "binding_climb": _xy_record(generator.generate_binding_channel_gcode(cut_direction="climb")),
        "binding_conventional": _xy_record(generator.generate_binding_channel_gcode(cut_direction="conventional")),
        "soundhole": _xy_record(generator.generate_soundhole_gcode()),
    }
    assert produced == fixture["styles"][style]


def test_a_bad_speed_is_reported_before_unresolved_evidence():
    generator = AcousticBodyGenerator.from_style(
        "j45", resolved_j45=resolve_brunel_v5(), spindle_rpm=0,
    )
    for method, kwargs in (
        ("generate_perimeter_gcode", {"cut_direction": "climb"}),
        ("generate_soundhole_gcode", {}),
        ("generate_binding_channel_gcode", {"cut_direction": "climb"}),
    ):
        with pytest.raises(PlannerInputError, match="must be > 0"):
            getattr(generator, method)(**kwargs)
    legal = AcousticBodyGenerator.from_style(
        "j45", resolved_j45=resolve_brunel_v5(), spindle_rpm=12000,
    )
    with pytest.raises(DatumContractError) as caught:
        legal.generate_perimeter_gcode(cut_direction="climb")
    assert caught.value.code == "provisional_evidence"


def test_route_reports_the_speed_before_the_datum(client, readiness_lifted):
    response = client.post(
        J45_BODY,
        params={"download": "false"},
        json={
            "cut_direction": "climb",
            "machine": {"spindle_rpm": 12001, "machine_profile_id": PROFILE},
        },
    )
    assert response.status_code == 422, response.text
    detail = response.json()["detail"]
    assert detail["reason"] == "PLANNER_INPUT_OUT_OF_RANGE"
    assert "spindle.max_rpm 12000" in detail["message"]
    assert "provisional_evidence" not in response.text


def test_ledger_closes_the_j4_rows():
    items = _items()
    for row_id in (122, 124, 126, 131):
        assert items[row_id]["status"] == "CLOSED"
        assert items[row_id]["closed"]["test"].endswith("test_j45_cut_j4_outline.py")
        assert items[row_id]["closes_in"] == "J4"
    assert "J2" not in items[126]["closes_in"]
    assert "declared v5 frame only" in items[126]["closed"]["note"]
    assert items[132]["closed"] is None
    assert items[132]["due_by"] == "sprint close"
    assert "no declared frame" in items[132]["item"]
