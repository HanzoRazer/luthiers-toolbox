"""MLD-006 B3: active readers cannot select either copy of the J-45 inset."""

import pytest

from app.generators.acoustic_body_generator import AcousticBodyGenerator, generate_acoustic_outline
from app.instrument_geometry.body import detailed_outlines, j45_bulge, outlines
from app.instrument_geometry.body.ibg import reference_outline_bridge
from app.instrument_geometry.datum import DatumContractError
from app.routers import binding_outline_resolver


class InsetSelected(AssertionError):
    pass


class InsetTripwire(list):
    def __len__(self):
        raise InsetSelected("live reader selected a legacy J-45 outline")

    def __iter__(self):
        raise InsetSelected("live reader iterated a legacy J-45 outline")


@pytest.fixture
def inset_tripwire(monkeypatch):
    """Positive control: this also instruments the base's two fallback slots."""
    points = InsetTripwire(j45_bulge.J45_BODY_OUTLINE)
    monkeypatch.setattr(j45_bulge, "J45_BODY_OUTLINE", points)
    monkeypatch.setattr(outlines, "J45_BODY_OUTLINE", points, raising=False)
    monkeypatch.setitem(outlines._DETAILED_OUTLINES, "j45", points)
    return points


def test_historical_reader_trips_detector(inset_tripwire):
    with pytest.raises(InsetSelected):
        list(j45_bulge.J45_BODY_OUTLINE)


def test_historical_json_reader_trips_but_active_loader_does_not(monkeypatch, inset_tripwire):
    monkeypatch.setattr(
        detailed_outlines.json, "load", lambda _: {"j45": inset_tripwire, "dreadnought": []},
    )
    with pytest.raises(InsetSelected):
        detailed_outlines.load_historical_j45_outline()
    assert detailed_outlines.load_active_outline_rows() == {"dreadnought": []}


@pytest.mark.parametrize("model", ["j45", "j_45", "gibson_j45", "J-45"])
@pytest.mark.parametrize("detailed", [True, False])
@pytest.mark.parametrize("json_row_present", [True, False])
def test_generic_outline_refuses_instead_of_using_either_copy_or_rectangle(
    monkeypatch, inset_tripwire, model, detailed, json_row_present,
):
    if not json_row_present:
        monkeypatch.delitem(outlines._DETAILED_OUTLINES, "j45")
    with pytest.raises(DatumContractError) as exc:
        list(outlines.get_body_outline(model, detailed=detailed))
    assert exc.value.code == "j45_outline_requires_datum"


def test_active_json_loaders_exclude_inset():
    assert "j45" not in detailed_outlines.BODY_OUTLINES
    assert "j45" not in binding_outline_resolver.load_body_outlines()
    assert "j45" not in reference_outline_bridge.load_body_outlines()


def test_reference_bridge_refuses_legacy_j45_but_keeps_dreadnought():
    with pytest.raises(ValueError, match="Unknown spec: j45"):
        reference_outline_bridge.ReferenceOutlineBridge("j45")
    assert reference_outline_bridge.ReferenceOutlineBridge("dreadnought").raw_waypoints


def test_direct_acoustic_preview_uses_v5_without_reading_inset(inset_tripwire):
    report = generate_acoustic_outline("j45")
    assert report.evidence_class == "drawing"
    assert report.provisional is True
    assert report.width_mm == pytest.approx(405.314, abs=0.002)
    assert AcousticBodyGenerator.from_project({"body_style": "j45"}).generate_outline() == report
    with pytest.raises(DatumContractError) as exc:
        generate_acoustic_outline("j45", scale=0.5)
    assert exc.value.code == "extra_scale"


def test_active_j45_preview_and_binding_routes_do_not_trip_detector(client, inset_tripwire):
    preview = client.post("/api/cam/guitar/acoustic/preview", json={"style": "j45"})
    assert preview.status_code == 200
    assert preview.json()["evidence_class"] == "drawing"
    design = client.post("/api/binding/design", json={"body_style": "j45"})
    strip = client.post("/api/binding/strip-length", json={"body_style": "j-45"})
    assert design.status_code == strip.status_code == 200
    assert design.json()["body_perimeter_mm"] == pytest.approx(strip.json()["perimeter_mm"], abs=0.01)
