"""Serialized readback of the internal Benedetto validation DXF.

Comparison tolerance is 1e-6 mm. The nut-span annotation is checked at its
three-decimal display precision against the exported endpoints.
"""

from __future__ import annotations

import io
from dataclasses import replace
from pathlib import Path

import ezdxf
import pytest

from app.generators.benedetto_headstock_dxf import (
    FEATURE_APP,
    LAYER_ANNOTATION,
    LAYER_NUT,
    LAYER_OUTLINE,
    LAYER_REFERENCE,
    LAYER_TUNERS,
    LIFECYCLE,
    VALIDATION_DXF_FILENAME,
    _serialize,
    export_benedetto_validation_dxf,
    serialized_feature_ids,
)
from app.instrument_geometry.datum import DatumContractError
from app.instrument_geometry.headstock.benedetto_datum import RESERVED_FEATURE_IDS, resolve_benedetto
from app.routers.headstock.dxf_export import (
    LAYER_NUTS,
    LAYER_OUTLINE as CANVAS_OUTLINE,
    LAYER_TUNERS as CANVAS_TUNERS,
    MM_PER_UNIT,
    ExportRequest,
    build_dxf,
)
from tests.test_ltb_benedetto_datum import TOLERANCE_MM, TUNER_SOURCES, mapped, synthetic_source

APP = Path(__file__).resolve().parents[1] / "app"


def _feature_id(entity) -> str:
    data = entity.get_xdata(FEATURE_APP)
    return next(value for code, value in data if code == 1000)


def _by_feature(document):
    """Feature id -> entity. Refuses a repeated id instead of silently keeping one entity."""
    found = {}
    for entity in document.modelspace():
        feature_id = _feature_id(entity)
        assert feature_id not in found, f"LTB_FEATURE {feature_id!r} is serialized more than once"
        found[feature_id] = entity
    return found


def _document():
    payload = export_benedetto_validation_dxf(synthetic_source())
    return payload, ezdxf.read(io.StringIO(payload.decode("utf-8")))


def test_serialized_header_and_outline() -> None:
    _payload, document = _document()
    assert document.dxfversion == "AC1024"
    assert document.header["$INSUNITS"] == 4
    outline = _by_feature(document)["outline"]
    assert outline.dxftype() == "LWPOLYLINE"
    assert outline.closed is True
    assert outline.dxf.layer == LAYER_OUTLINE
    for exported, vertex in zip(outline.get_points("xy"), synthetic_source().outline):
        assert tuple(exported) == pytest.approx(mapped(vertex.point), abs=TOLERANCE_MM)


def test_serialized_tuners_nut_and_fiducial() -> None:
    found = _by_feature(_document()[1])
    for feature_id, center in (("bass-1", (1.0, 7.0)), ("treble-3", (3.0, 5.0))):
        circle = found[feature_id]
        assert circle.dxftype() == "CIRCLE"
        assert circle.dxf.layer == LAYER_TUNERS
        assert (circle.dxf.center.x, circle.dxf.center.y) == pytest.approx(mapped(center), abs=TOLERANCE_MM)
        assert circle.dxf.radius == pytest.approx(4.7625, abs=TOLERANCE_MM)
    nut = found["nut"]
    assert nut.dxf.layer == LAYER_NUT
    assert (nut.dxf.start.x, nut.dxf.start.y) == pytest.approx((-22.225, 0.0), abs=TOLERANCE_MM)
    assert (nut.dxf.end.x, nut.dxf.end.y) == pytest.approx((22.225, 0.0), abs=TOLERANCE_MM)
    fiducial = found["fiducial"]
    assert fiducial.dxftype() == "POINT"
    assert fiducial.dxf.layer == LAYER_REFERENCE
    assert (fiducial.dxf.location.x, fiducial.dxf.location.y) == pytest.approx((12.7, 101.6), abs=TOLERANCE_MM)


def test_serialized_legend_names_synthetic_evidence() -> None:
    payload, document = _document()
    found = _by_feature(document)
    span_note = found["nut-span"].dxf.text
    nut = found["nut"]
    assert span_note == "nut span 44.450 mm"
    assert span_note.endswith(f"{abs(nut.dxf.end.x - nut.dxf.start.x):.3f} mm")
    legend = found["legend"]
    assert legend.dxf.layer == LAYER_ANNOTATION
    assert "VALIDATION ONLY" in legend.dxf.text
    assert "Synthetic evidence" in legend.dxf.text
    text = payload.decode("utf-8").lower()
    assert "g01" not in text and "kerf" not in text and "toolpath" not in text
    assert VALIDATION_DXF_FILENAME.endswith("validation-synthetic.dxf")
    assert LIFECYCLE.lifecycle_status == "R_AND_D_EXCLUDED"
    assert LIFECYCLE.runtime_callable == "script_only"


def test_refusal_returns_no_dxf_bytes(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse_write(*_args, **_kwargs):
        raise AssertionError("DXF bytes were started")

    monkeypatch.setattr("app.generators.benedetto_headstock_dxf.create_document", refuse_write)
    with pytest.raises(DatumContractError):
        export_benedetto_validation_dxf(synthetic_source(revision=""))


def test_writer_is_not_mounted_on_a_manufacturing_route() -> None:
    transition = (APP / "routers" / "neck" / "headstock_transition_export.py").read_text(encoding="utf-8")
    canvas = (APP / "routers" / "headstock" / "dxf_export.py").read_text(encoding="utf-8")
    assert "benedetto_headstock_dxf" not in transition
    assert "benedetto_headstock_dxf" not in canvas
    assert "export_benedetto_validation_dxf" not in transition


def test_legacy_canvas_export_keeps_its_scaled_entities() -> None:
    document = build_dxf(ExportRequest(
        outline_path="M 50 100 L 150 100 L 150 200 L 50 200 Z",
        tuner_holes=[{"x": 70, "y": 150, "radius": 4.0}],
        kerf_mm=0.0,
        dogbone=False,
    ))
    polylines = [entity for entity in document.modelspace() if entity.dxftype() == "LWPOLYLINE"]
    outline = next(entity for entity in polylines if entity.dxf.layer == CANVAS_OUTLINE)
    assert outline.closed is True
    expected = (
        (50 * MM_PER_UNIT, 100 * MM_PER_UNIT),
        (150 * MM_PER_UNIT, 100 * MM_PER_UNIT),
        (150 * MM_PER_UNIT, 200 * MM_PER_UNIT),
        (50 * MM_PER_UNIT, 200 * MM_PER_UNIT),
    )
    for exported, point in zip(outline.get_points("xy"), expected):
        assert tuple(exported) == pytest.approx(point, abs=1e-9)
    circle = next(entity for entity in document.modelspace() if entity.dxftype() == "CIRCLE")
    assert circle.dxf.layer == CANVAS_TUNERS
    assert circle.dxf.radius == pytest.approx(4.0 * MM_PER_UNIT, abs=1e-9)
    nut = next(entity for entity in document.modelspace() if entity.dxf.layer == LAYER_NUTS)
    assert (nut.dxf.start.x, nut.dxf.start.y) == pytest.approx((65 * MM_PER_UNIT, 298 * MM_PER_UNIT), abs=1e-9)


# --- feature-id namespace (PR #507 review) ----------------------------------


def test_serialized_feature_ids_are_the_complete_unique_set() -> None:
    document = _document()[1]
    serialized = [_feature_id(entity) for entity in document.modelspace()]
    tuner_ids = [feature_id for feature_id, _side, _center in TUNER_SOURCES]
    assert serialized == ["outline", *tuner_ids, "nut", "fiducial", "nut-span", "legend"]
    assert len(set(serialized)) == len(serialized) == 11
    assert tuple(serialized) == serialized_feature_ids(resolve_benedetto(synthetic_source()))


def test_all_six_tuner_circles_read_back() -> None:
    found = _by_feature(_document()[1])
    assert len(TUNER_SOURCES) == 6
    for feature_id, _side, center in TUNER_SOURCES:
        circle = found[feature_id]
        assert circle.dxftype() == "CIRCLE"
        assert circle.dxf.layer == LAYER_TUNERS
        assert (circle.dxf.center.x, circle.dxf.center.y) == pytest.approx(mapped(center), abs=TOLERANCE_MM)
        assert circle.dxf.radius == pytest.approx(0.375 * 25.4 / 2.0, abs=TOLERANCE_MM)


@pytest.mark.parametrize("reserved", sorted(RESERVED_FEATURE_IDS))
def test_tuner_using_a_writer_id_is_refused(reserved: str) -> None:
    source = synthetic_source()
    tuners = source.tuners[:-1] + (replace(source.tuners[-1], feature_id=reserved),)
    with pytest.raises(DatumContractError) as caught:
        export_benedetto_validation_dxf(replace(source, tuners=tuners))
    assert caught.value.code == "duplicate_tuner"


@pytest.mark.parametrize("reserved", sorted(RESERVED_FEATURE_IDS))
def test_fiducial_using_a_writer_id_is_refused(reserved: str) -> None:
    with pytest.raises(DatumContractError) as caught:
        export_benedetto_validation_dxf(synthetic_source(fiducial_id=reserved))
    assert caught.value.code == "duplicate_feature"


def test_reserved_set_is_what_the_writer_emits_on_its_own() -> None:
    """The reservation and the writer cannot drift: fixed ids = all ids minus source ids."""
    resolved = resolve_benedetto(synthetic_source())
    source_ids = {tuner.feature_id for tuner in resolved.tuners} | {resolved.fiducial_id}
    assert set(serialized_feature_ids(resolved)) - source_ids == RESERVED_FEATURE_IDS


@pytest.mark.parametrize("repeated", ["legend", "bass-1", ""])
def test_writer_refuses_a_repeated_id_from_a_resolved_record(monkeypatch: pytest.MonkeyPatch, repeated: str) -> None:
    """Second line of defence: a resolved record built without the resolver still cannot repeat an id."""
    def refuse_write(*_args, **_kwargs):
        raise AssertionError("DXF bytes were started")

    resolved = resolve_benedetto(synthetic_source())
    tuners = resolved.tuners[:-1] + (replace(resolved.tuners[-1], feature_id=repeated),)
    monkeypatch.setattr("app.generators.benedetto_headstock_dxf.create_document", refuse_write)
    with pytest.raises(DatumContractError) as caught:
        _serialize(replace(resolved, tuners=tuners))
    assert caught.value.code == "duplicate_feature"
