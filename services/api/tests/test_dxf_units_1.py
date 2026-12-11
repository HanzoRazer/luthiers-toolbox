"""DXF-UNITS-1: every DXF the app writes says what units its geometry is in.

Reproduced on main 9465df13 (open item 98): dxf_compat.create_document() left
ezdxf's default $INSUNITS=6 (metres) on every R13+ document, so an R2000 export
of millimetre geometry read 1000x too large in any units-aware reader; and the
three pass-through exporters (layer_consolidator, contour_reconstruction,
dxf_preprocessor.normalize_dxf_format) dropped the source's units, so an inch
upload came back labelled metres.

Now: generators that build millimetre geometry get $INSUNITS=4; pass-throughs
carry the source's own label (none -> 0, unitless) unless the caller declares one.
"""
from __future__ import annotations

import io

import ezdxf
import pytest

from app.util.dxf_compat import DXF_VERSIONS, create_document

# R13/R14 are listed but ezdxf cannot create them (DXFVersionError on main too; open-items row).
R13_PLUS = [v for v in DXF_VERSIONS if v not in ("R12", "R13", "R14")]


def _write(doc) -> bytes:
    s = io.StringIO()
    doc.write(s)
    return s.getvalue().encode()


def _read(data):
    """Parse DXF text or bytes. Line endings are normalised first: files saved on
    Windows are CRLF, and ezdxf.read() on a CRLF StringIO misreads the header and
    falls back to defaults ($INSUNITS 6), which would fake this whole check."""
    text = data.decode() if isinstance(data, bytes) else data
    return ezdxf.read(io.StringIO(text.replace("\r\n", "\n")))


def _units(data) -> object:
    """$INSUNITS as written in the file (None when the file carries none)."""
    doc = _read(data)
    return doc.header.get("$INSUNITS") if "$INSUNITS" in doc.header else None


def _extent(data, axis=0, layer=None) -> float:
    """Size along an axis from the entities' own coordinates. ezdxf.bbox is not
    used: on CI's ezdxf/numpy pairing it raises TypeError (_NoValueType)."""
    doc = _read(data)
    msp = doc.modelspace()
    vals = []
    for e in (msp.query(f'*[layer=="{layer}"]') if layer else msp):
        kind = e.dxftype()
        if kind == "LINE":
            vals += [e.dxf.start[axis], e.dxf.end[axis]]
        elif kind == "LWPOLYLINE":
            vals += [pt[axis] for pt in e.get_points("xy")]
        elif kind == "POLYLINE":
            vals += [v.dxf.location[axis] for v in e.vertices]
        elif kind in ("CIRCLE", "ARC"):
            vals += [e.dxf.center[axis] - e.dxf.radius, e.dxf.center[axis] + e.dxf.radius]
    assert vals, "no measurable entities"
    return float(max(vals) - min(vals))


def _rect_lines(msp, w, h, layer="0"):
    for a, b in (((0, 0), (w, 0)), ((w, 0), (w, h)), ((w, h), (0, h)), ((0, h), (0, 0))):
        msp.add_line(a, b, dxfattribs={"layer": layer})


def _source(version, insunits, build):
    doc = ezdxf.new(version)
    if insunits is None:
        if "$INSUNITS" in doc.header:
            del doc.header["$INSUNITS"]
    else:
        doc.header["$INSUNITS"] = insunits
    build(doc.modelspace())
    return _write(doc)


# --- the helper -----------------------------------------------------------------

@pytest.mark.parametrize("version", R13_PLUS)
def test_create_document_writes_millimetres_for_r13_and_later(version):
    back = _read(_write(create_document(version)))
    assert back.header["$INSUNITS"] == 4 and back.header["$MEASUREMENT"] == 1


def test_create_document_r12_file_carries_no_units():
    assert _units(_write(create_document("R12"))) is None


# --- generators of millimetre geometry: relabelled 6 -> 4 -------------------------

def test_bracing_export_r2000_reads_back_as_mm():
    from fastapi.testclient import TestClient

    from app.main import app

    r = TestClient(app).post("/api/art-studio/bracing/export-dxf", json={
        "braces": [{"length_mm": 300.0, "width_mm": 12.0, "x_mm": 0.0, "y_mm": 0.0}],
        "dxf_version": "R2000"})
    assert r.status_code == 200, r.text[:300]
    assert _units(r.content) == 4
    assert _extent(r.content) == pytest.approx(300.0, abs=1.0)  # the brace is 300 mm long


def test_inlay_export_r2000_reads_back_as_mm():
    from app.calculators.inlay_calc import InlayCalcInput, calculate_fretboard_inlays, generate_inlay_dxf_string

    text = generate_inlay_dxf_string(calculate_fretboard_inlays(InlayCalcInput()), dxf_version="R2000")
    assert _units(text) == 4
    assert 100.0 < _extent(text) < 700.0  # dots along a fretboard, in mm


@pytest.mark.parametrize("which, length, layer", [("bridge", 120.0, "BRIDGE_OUTLINE"), ("saddle", 72.0, None)])
def test_archtop_bridge_and_saddle_read_back_as_mm(tmp_path, which, length, layer):
    if which == "bridge":
        from app.cam.archtop_bridge_generator import generate_bridge_dxf as gen
    else:
        from app.cam.archtop_saddle_generator import generate_saddle_dxf as gen
    out = tmp_path / f"{which}.dxf"
    assert gen({}, output_path=str(out))["ok"] is True
    data = out.read_bytes()
    assert _units(data) == 4
    assert _extent(data, layer=layer) == pytest.approx(length, abs=2.0)  # bridge outline 120 mm, saddle 72 mm


# --- pass-throughs: the source's units, or the caller's declared ones -------------

def _consolidate(tmp_path, data, **kw) -> bytes:
    from app.cam.layer_consolidator import LayerConsolidator

    src, dst = tmp_path / "in.dxf", tmp_path / "out.dxf"
    src.write_bytes(data)
    LayerConsolidator(precision=2, close_tolerance_mm=2.0).consolidate(str(src), str(dst), body_layer_names=["BODY"], **kw)
    return dst.read_bytes()


def _reconstruct(data, **kw) -> bytes:
    from app.routers.blueprint_cam.contour_reconstruction import reconstruct_contours

    res = reconstruct_contours(data, dxf_version="R2000", **kw)
    assert res.dxf_bytes, (res.errors, res.warnings)
    return res.dxf_bytes


def _normalize(data, **kw) -> bytes:
    from app.routers.blueprint_cam.dxf_preprocessor import normalize_dxf_format

    out, _, new_version, _ = normalize_dxf_format(data, **kw)
    return out


INCH_R2010 = lambda: _source("R2010", 1, lambda m: _rect_lines(m, 4, 2, "BODY"))  # 4 x 2 in
UNITLESS_R12 = lambda: _source("R12", None, lambda m: _rect_lines(m, 100, 60, "BODY"))


@pytest.mark.parametrize("run", ["reconstruct", "normalize"])
def test_an_inch_labelled_upload_stays_inch(tmp_path, run):
    out = {"reconstruct": _reconstruct, "normalize": _normalize}[run](INCH_R2010())
    assert _units(out) == 1


def test_layer_consolidator_keeps_an_inch_label_in_place(tmp_path):
    """Guard: an R2000+ source is consolidated in place, so its label was kept before too."""
    data = _source("R2000", 1, lambda m: _rect_lines(m, 4, 2, "BODY"))
    assert _units(_consolidate(tmp_path, data)) == 1


@pytest.mark.parametrize("run", ["consolidate", "reconstruct", "normalize"])
def test_a_unitless_r12_upload_gives_unitless(tmp_path, run):
    fn = {"consolidate": lambda d: _consolidate(tmp_path, d), "reconstruct": _reconstruct, "normalize": _normalize}[run]
    assert _units(fn(UNITLESS_R12())) == 0


@pytest.mark.parametrize("run", ["consolidate", "reconstruct", "normalize"])
def test_a_declared_unit_overrides_the_source_label(tmp_path, run):
    fn = {"consolidate": lambda d, **k: _consolidate(tmp_path, d, **k), "reconstruct": _reconstruct, "normalize": _normalize}[run]
    assert _units(fn(UNITLESS_R12(), declared_units=4)) == 4
    assert _units(fn(INCH_R2010(), declared_units=4)) == 4
