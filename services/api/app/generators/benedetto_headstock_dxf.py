"""Internal Benedetto headstock validation DXF.

The callable returns bytes. It is not mounted on a route, and it does not
apply cutter compensation or emit machining instructions.
"""

from __future__ import annotations

import io

import ezdxf
from ezdxf import units

from app.instrument_geometry.datum import DatumContractError
from app.instrument_geometry.headstock.benedetto_datum import (
    LEGEND_ID,
    NUT_ID,
    NUT_SPAN_ID,
    OUTLINE_ID,
    BenedettoSource,
    ResolvedBenedetto,
    resolve_benedetto,
)
from app.util.dxf_compat import create_document
from app.util.dxf_lifecycle_guard import (
    DxfLifecycleContext,
    assert_dxf_lifecycle_context,
)

DXF_VERSION = "R2010"
FEATURE_APP = "LTB_FEATURE"
VALIDATION_DXF_FILENAME = "benedetto-headstock-validation-synthetic.dxf"
ANNOTATION_PRECISION = 3

LAYER_OUTLINE = "HS_VAL_OUTLINE"
LAYER_TUNERS = "HS_VAL_TUNERS"
LAYER_NUT = "HS_VAL_NUT"
LAYER_REFERENCE = "HS_VAL_REFERENCE"
LAYER_ANNOTATION = "HS_VAL_ANNOTATION"

LIFECYCLE = DxfLifecycleContext(
    source_module=__name__,
    export_type="dxf-create-only",
    dxf_version=DXF_VERSION,
    lifecycle_status="R_AND_D_EXCLUDED",
    runtime_callable="script_only",
    authority_context="preview_only",
    provenance_status="YES",
)

_LEGEND = (
    "VALIDATION ONLY. Synthetic evidence. Headstock face, millimetres. "
    "+X treble, +Y toward the tip, origin at the nut midpoint. "
    "Not a manufacturing drawing."
)


def export_benedetto_validation_dxf(source: BenedettoSource) -> bytes:
    """Resolve the source, then serialize a validation DXF. Refusal writes nothing."""
    resolved = resolve_benedetto(source)
    return _serialize(resolved)


def serialized_feature_ids(resolved: ResolvedBenedetto) -> tuple[str, ...]:
    """Every LTB_FEATURE value the writer emits, one per entity, in write order."""
    return (
        OUTLINE_ID,
        *(tuner.feature_id for tuner in resolved.tuners),
        NUT_ID,
        resolved.fiducial_id,
        NUT_SPAN_ID,
        LEGEND_ID,
    )


def _require_unique_feature_ids(resolved: ResolvedBenedetto) -> None:
    ids = serialized_feature_ids(resolved)
    repeated = sorted({feature_id for feature_id in ids if ids.count(feature_id) > 1})
    if repeated or not all(ids):
        raise DatumContractError("duplicate_feature", ", ".join(repeated) or "empty feature id")


def _serialize(resolved: ResolvedBenedetto) -> bytes:
    _require_unique_feature_ids(resolved)
    assert_dxf_lifecycle_context(LIFECYCLE)
    document = create_document(version=DXF_VERSION, setup=True)
    document.units = units.MM
    document.appids.add(FEATURE_APP)
    _add_layers(document)
    model = document.modelspace()
    _tag(model.add_lwpolyline(
        list(resolved.outline_mm),
        close=True,
        dxfattribs={"layer": LAYER_OUTLINE},
    ), OUTLINE_ID)
    for tuner in resolved.tuners:
        _tag(model.add_circle(
            center=tuner.center_mm,
            radius=tuner.radius_mm,
            dxfattribs={"layer": LAYER_TUNERS},
        ), tuner.feature_id)
    _tag(model.add_line(
        resolved.nut_bass_mm,
        resolved.nut_treble_mm,
        dxfattribs={"layer": LAYER_NUT},
    ), NUT_ID)
    _tag(model.add_point(
        resolved.fiducial_mm,
        dxfattribs={"layer": LAYER_REFERENCE},
    ), resolved.fiducial_id)
    span = f"{resolved.nut_span_mm:.{ANNOTATION_PRECISION}f}"
    span_note = model.add_text(
        f"nut span {span} mm",
        dxfattribs={"layer": LAYER_ANNOTATION, "height": 2.5},
    )
    span_note.set_placement((0.0, -5.0))
    _tag(span_note, NUT_SPAN_ID)
    legend = model.add_text(
        _LEGEND,
        dxfattribs={"layer": LAYER_ANNOTATION, "height": 2.0},
    )
    legend.set_placement((0.0, -10.0))
    _tag(legend, LEGEND_ID)
    buffer = io.StringIO()
    document.write(buffer)
    return buffer.getvalue().encode("utf-8")


def _add_layers(document: ezdxf.document.Drawing) -> None:
    document.layers.add(name=LAYER_OUTLINE, color=1)
    document.layers.add(name=LAYER_TUNERS, color=3)
    document.layers.add(name=LAYER_NUT, color=5)
    document.layers.add(name=LAYER_REFERENCE, color=4)
    document.layers.add(name=LAYER_ANNOTATION, color=8)


def _tag(entity, feature_id: str):
    entity.set_xdata(FEATURE_APP, [(1000, feature_id)])
    return entity
