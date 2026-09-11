"""
INV-037 R5-U — validators report, transformers transform, through the route.

POST /api/vectorizer/extract: spec / sheet / feature scales are findings with a
suggested transformation; the only way output scale changes is the declared
``transformation`` request parameter, and that response carries its record
(input copy, factor + reference/reason, output digest, provenance).

Inputs are source-true synthetic outlines (parametric, custody-safe).
"""

from __future__ import annotations

import base64
import math
import re

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)

STRAT_L, STRAT_W = 458.79, 322.26
BENEDETTO_L, BENEDETTO_W = 527.05, 431.8


def _outline(length_mm, width_mm, n=240):
    def f(t):
        lower = 1.00 * math.exp(-((t - 0.30) / 0.22) ** 2)
        upper = 0.78 * math.exp(-((t - 0.76) / 0.16) ** 2)
        return max(lower, upper, 0.62 * math.exp(-((t - 0.55) / 0.30) ** 2))
    ts = np.linspace(0.0, 1.0, n // 2)
    hw = np.array([f(t) for t in ts]) * np.sin(np.pi * ts) ** 0.35
    hw = hw / hw.max() * (width_mm / 2.0)
    pts = np.concatenate([np.stack([hw, ts * length_mm], 1), np.stack([-hw[::-1], (ts * length_mm)[::-1]], 1)])
    pts[:, 0] = (pts[:, 0] - pts[:, 0].min()) / np.ptp(pts[:, 0]) * width_mm
    return pts


def _png_filled(length_mm, width_mm, mpp=0.5, margin=60.0):
    pts = _outline(length_mm, width_mm) + margin
    img = np.full((int((length_mm + 2 * margin) / mpp), int((width_mm + 2 * margin) / mpp), 3), 255, np.uint8)
    px = pts / mpp
    px[:, 1] = img.shape[0] - px[:, 1]
    cv2.fillPoly(img, [np.round(px).astype(np.int32).reshape(-1, 1, 2)], (0, 0, 0))
    return base64.b64encode(cv2.imencode(".png", img)[1].tobytes()).decode()


def _png_sheet(length_mm, width_mm, page_mm, mpp=0.5):
    pw, ph = page_mm
    img = np.full((int(ph / mpp), int(pw / mpp), 3), 255, np.uint8)
    pts = _outline(length_mm, width_mm)
    pts[:, 0] += pw * 0.67 - width_mm / 2
    pts[:, 1] += (ph - length_mm) / 2
    px = pts / mpp
    px[:, 1] = img.shape[0] - px[:, 1]
    cv2.polylines(img, [np.round(px).astype(np.int32).reshape(-1, 1, 2)], True, (0, 0, 0), 4)
    return base64.b64encode(cv2.imencode(".png", img)[1].tobytes()).decode()


def _svg_pts(resp_json):
    nums = [float(v) for v in re.findall(r"-?\d+\.?\d*", resp_json.get("svg_path_d") or "")]
    return np.array(nums, dtype=float).reshape(-1, 2)


def _extent(pts):
    return pts.max(axis=0) - pts.min(axis=0)


def _post(**body):
    r = client.post("/api/vectorizer/extract", json=body)
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture(scope="module")
def available():
    st = client.get("/api/vectorizer/status").json()
    if not st.get("available"):
        pytest.skip(f"photo vectorizer unavailable: {st.get('error')}")
    return True


@pytest.fixture(scope="module")
def benedetto_b64():
    return _png_filled(BENEDETTO_L, BENEDETTO_W)


@pytest.fixture(scope="module")
def ai_runs(available, benedetto_b64):
    base = dict(image_b64=benedetto_b64, media_type="image/png", export_svg=True, export_dxf=True, source_type="ai")
    with_spec = _post(**base, spec_name="benedetto_17")
    without = _post(**base)
    return base, with_spec, without


def test_ai_spec_is_reported_not_applied(ai_runs):
    _, with_spec, without = ai_runs
    np.testing.assert_array_equal(_svg_pts(with_spec), _svg_pts(without))  # validator purity via the route
    [finding] = [f for f in with_spec["findings"] if f["guard"] == "G13_ai_spec_scale"]
    assert finding["verdict"] == "WARN"
    assert finding["suggested_transformation"]["operation"] == "scale"
    # K4: truthful reporting on a run that suggests a rescale
    assert with_spec["metrics"]["scale_source"] == "none"
    assert with_spec["validation_passed"] is False
    assert with_spec["transformation"] is None
    assert with_spec["body_height_mm"] == 0.0


def test_declared_transformation_returns_recorded_new_artifact(ai_runs):
    base, with_spec, _ = ai_runs
    st = with_spec["findings"][0]["suggested_transformation"]
    applied = _post(**base, spec_name="benedetto_17", transformation={
        "operation": "scale", "factor": st["factor"], "factor_source": "suggested",
        "finding_guard": "G13_ai_spec_scale", "reference": st["reference"], "reason": st["reason"],
        "requested_by": "test:route"})
    rec = applied["transformation"]
    assert rec["operation"] == "scale"
    assert rec["parameters"]["factor"] == st["factor"]
    assert rec["provenance"] == {"operation": "scale", "factor_source": "suggested",
                                 "finding_guard": "G13_ai_spec_scale", "reference": st["reference"],
                                 "reason": st["reason"], "requested_by": "test:route"}
    input_pts = np.array(rec["input"]["geometry"]["BODY_OUTLINE"][0])
    np.testing.assert_allclose(input_pts, _svg_pts(with_spec), atol=0.01)   # input = the untransformed artifact
    np.testing.assert_allclose(_svg_pts(applied), input_pts * st["factor"], atol=0.01)
    assert rec["input"]["sha256"] and rec["output"]["sha256"] and rec["input"]["sha256"] != rec["output"]["sha256"]
    assert applied["metrics"]["scale_source"] == "declared_transformation"


@pytest.mark.parametrize("body", [
    dict(source_type="ai", spec_name="benedetto_17"),
    dict(source_type="ai"),
    dict(source_type="blueprint"),
    dict(source_type="ai", spec_name="benedetto_17",
         transformation={"operation": "scale", "factor": 0.5, "requested_by": "test:route"}),
])
def test_no_unrecorded_scale_change(available, benedetto_b64, body):
    """Per route variant: output extent differs from the unscaled extraction only with a record."""
    reference = _post(image_b64=benedetto_b64, media_type="image/png", export_svg=True, source_type=body["source_type"])
    resp = _post(image_b64=benedetto_b64, media_type="image/png", export_svg=True, **body)
    pts, ref_pts = _svg_pts(resp), _svg_pts(reference)
    if pts.size and ref_pts.size:
        changed = not np.allclose(np.sort(_extent(pts)), np.sort(_extent(ref_pts)), atol=0.01)
        assert changed == (resp["transformation"] is not None)


@pytest.mark.parametrize("bad", [
    {"operation": "scale", "factor": 0},
    {"operation": "scale", "factor": 1.2, "factor_source": "suggested"},
    {"operation": "shear", "factor": 1.2},
])
def test_invalid_transformation_is_422(available, benedetto_b64, bad):
    r = client.post("/api/vectorizer/extract", json={"image_b64": benedetto_b64, "media_type": "image/png",
                                                     "source_type": "ai", "transformation": bad})
    assert r.status_code == 422


def test_blueprint_raster_scale_is_unknown(available):
    """Client blueprint-mode payload (no spec, no known width) on an A1 raster."""
    j = _post(image_b64=_png_sheet(STRAT_L, STRAT_W, (594.0, 841.0)), source_type="blueprint",
              export_svg=True, export_dxf=True, gap_closing_level="normal")
    assert j["metrics"]["scale_source"] == "unknown"
    assert j["body_height_mm"] == 0.0
    assert j["artifacts"]["dxf"]["present"] is False
    [c7] = [f for f in j["findings"] if f["guard"] == "C7_sheet_scale"]
    assert c7["verdict"] == "BLOCK"
    # the former silent x1.43 (A0 assumed on an A1 sheet) is now only a suggestion
    assert c7["suggested_transformation"]["factor"] / 0.5 == pytest.approx(1189.0 / 841.0, rel=1e-3)
    assert j["validation_passed"] is False


def test_blueprint_pdf_uses_page_size(available):
    fitz = pytest.importorskip("fitz")
    pw, ph = 594.0, 841.0
    pt = 72 / 25.4
    doc = fitz.open()
    page = doc.new_page(width=pw * pt, height=ph * pt)
    pts = _outline(STRAT_L, STRAT_W)
    pts[:, 0] += pw * 0.67 - STRAT_W / 2
    pts[:, 1] += (ph - STRAT_L) / 2
    poly = [fitz.Point(x * pt, (ph - y) * pt) for x, y in pts]
    page.draw_polyline(poly + [poly[0]], color=(0, 0, 0), width=1.2)
    pdf = doc.tobytes()
    doc.close()
    j = _post(image_b64=base64.b64encode(pdf).decode(), media_type="application/pdf", source_type="blueprint",
              export_svg=True, export_dxf=True)
    assert j["metrics"]["scale_source"] == "document_page"
    assert j["body_height_mm"] == pytest.approx(STRAT_L, rel=0.01)
    assert j["artifacts"]["dxf"]["present"] is True


def test_blueprint_size_band_rejection_is_reported(available):
    j = _post(image_b64=_png_sheet(240.0, 163.0, (841.0, 1189.0)), source_type="blueprint", export_svg=True)
    [g19] = [f for f in j["findings"] if f["guard"] == "G19_body_size_band"]
    assert g19["verdict"] == "BLOCK"
    assert g19["measured"]["rejected"][0]["height_mm"] == pytest.approx(240.0, abs=8.0)
    assert g19["measured"]["band_mm"]["min_height_mm"] == 350.0  # band values unchanged
