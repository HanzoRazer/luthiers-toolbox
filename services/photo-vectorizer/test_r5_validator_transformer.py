"""
INV-037 R5-U — validator / transformer separation in the photo vectorizer.

Governing rule (owner, 2026-09-11): a validator reports (PASS / WARN / BLOCK); a
transformer transforms; no validation or safety operation may silently alter
geometry. Every former silent rescale or trim is a finding carrying a suggested
transformation, applied only through a declared ``TransformationRequest`` that
returns a new artifact with its record.

Inputs are source-true synthetic outlines (the parametric, custody-safe body
shape used by the INV-037 guards census), never traced plan geometry.
"""

from __future__ import annotations

import hashlib
import math
from pathlib import Path

import cv2
import numpy as np
import pytest

from light_line_body_extractor import create_acoustic_body_config, extract_body_from_image
from photo_vectorizer_v2 import (
    FamilyClassification,
    FeatureContour,
    FeatureScaleCalibrator,
    FeatureType,
    InstrumentFamily,
    PhotoVectorizerV2,
    ScaleCalibrator,
    ScaleSource,
    TransformationRequest,
    apply_scale_transformation,
    apply_trim_transformation,
    body_height_cap_finding,
)


# ─── Source-true synthetic fixtures ───────────────────────────────────────────

def body_outline_mm(length_mm: float, width_mm: float, n: int = 240) -> np.ndarray:
    """Generic closed body outline whose bbox is exactly length x width (mm)."""
    def f(t: float) -> float:
        lower = 1.00 * math.exp(-((t - 0.30) / 0.22) ** 2)
        upper = 0.78 * math.exp(-((t - 0.76) / 0.16) ** 2)
        return max(lower, upper, 0.62 * math.exp(-((t - 0.55) / 0.30) ** 2))
    ts = np.linspace(0.0, 1.0, n // 2)
    env = np.sin(np.pi * ts) ** 0.35
    hw = np.array([f(t) for t in ts]) * env
    hw = hw / hw.max() * (width_mm / 2.0)
    ys = ts * length_mm
    pts = np.concatenate([np.stack([hw, ys], axis=1), np.stack([-hw[::-1], ys[::-1]], axis=1)])
    pts[:, 0] = (pts[:, 0] - pts[:, 0].min()) / (pts[:, 0].max() - pts[:, 0].min()) * width_mm
    pts[:, 1] = (pts[:, 1] - pts[:, 1].min()) / (pts[:, 1].max() - pts[:, 1].min()) * length_mm
    return pts


def render_page(length_mm, width_mm, mm_per_px, margin_mm=60.0, filled=True):
    pts = body_outline_mm(length_mm, width_mm)
    w_px = int(round((pts[:, 0].max() + 2 * margin_mm) / mm_per_px))
    h_px = int(round((pts[:, 1].max() + 2 * margin_mm) / mm_per_px))
    img = np.full((h_px, w_px, 3), 255, np.uint8)
    px = (pts + margin_mm) / mm_per_px
    px[:, 1] = h_px - px[:, 1]
    poly = np.round(px).astype(np.int32).reshape(-1, 1, 2)
    if filled:
        cv2.fillPoly(img, [poly], (0, 0, 0))
    else:
        cv2.polylines(img, [poly], True, (0, 0, 0), 4)
    return img


def sheet_page(length_mm, width_mm, page_mm, mm_per_px=0.5):
    """Blueprint-like sheet: body outline stroke in the right part of a page."""
    pw, ph = page_mm
    img = np.full((int(ph / mm_per_px), int(pw / mm_per_px), 3), 255, np.uint8)
    pts = body_outline_mm(length_mm, width_mm)
    pts[:, 0] += pw * 0.67 - width_mm / 2
    pts[:, 1] += (ph - length_mm) / 2
    px = pts / mm_per_px
    px[:, 1] = img.shape[0] - px[:, 1]
    cv2.polylines(img, [np.round(px).astype(np.int32).reshape(-1, 1, 2)], True, (0, 0, 0), 4)
    return img


def digest(arr) -> str:
    return hashlib.sha256(np.ascontiguousarray(arr).tobytes()).hexdigest()


def svg_points(path: str) -> np.ndarray:
    import re
    text = Path(path).read_text(encoding="utf-8")
    d = " ".join(re.findall(r'd="([^"]+)"', text))
    nums = [float(v) for v in re.findall(r"-?\d+\.?\d*", d)]
    return np.array(nums, dtype=float).reshape(-1, 2)


STRAT_L, STRAT_W = 458.79, 322.26      # Fender 1962 factory drawing (source-true)
BENEDETTO_L, BENEDETTO_W = 527.05, 431.8  # owner-ruled 2026-09-10


@pytest.fixture(scope="module")
def vectorizer():
    return PhotoVectorizerV2()


# ─── G11: ScaleCalibrator spec branch ─────────────────────────────────────────

class TestSpecScaleIsAValidator:

    @pytest.mark.parametrize("spec_name", ["stratocaster", "telecaster", "les_paul", "es335", "dreadnought"])
    def test_spec_never_changes_applied_scale(self, spec_name):
        img = np.full((50, 50, 3), 255, np.uint8)
        before = digest(img)
        true_mpp = 0.4
        with_spec = ScaleCalibrator().calibrate(img, spec_name=spec_name, body_height_px=STRAT_L / true_mpp)
        without = ScaleCalibrator().calibrate(img, body_height_px=STRAT_L / true_mpp)
        assert digest(img) == before
        assert with_spec.mm_per_px == without.mm_per_px
        assert with_spec.source == without.source != ScaleSource.INSTRUMENT_SPEC

    def test_spec_hypothesis_is_a_suggested_transformation(self):
        img = np.full((50, 50, 3), 255, np.uint8)
        cal = ScaleCalibrator().calibrate(img, spec_name="stratocaster", body_height_px=1000.0)
        [finding] = cal.findings
        assert finding.guard == "G11_spec_scale"
        assert finding.verdict == "WARN"
        st = finding.suggested_transformation
        assert st["operation"] == "scale"
        # applied x factor reproduces the former silent spec scale (406 mm / 1000 px)
        assert cal.mm_per_px * st["factor"] == pytest.approx(406.0 / 1000.0)
        assert cal.working.source == ScaleSource.INSTRUMENT_SPEC

    def test_user_dimension_carries_no_hypothesis(self):
        img = np.full((50, 50, 3), 255, np.uint8)
        cal = ScaleCalibrator().calibrate(img, known_mm=400.0, known_px=800.0,
                                          spec_name="stratocaster", body_height_px=1000.0)
        assert cal.source == ScaleSource.USER_DIMENSION
        assert cal.findings == []
        assert cal.working is None


# ─── C2 / K5: FeatureScaleCalibrator ──────────────────────────────────────────

def _soundhole(diam_px: float) -> FeatureContour:
    return FeatureContour(points_px=np.zeros((4, 1, 2), np.int32), feature_type=FeatureType.SOUNDHOLE,
                          bbox_px=(0, 0, int(round(diam_px)), int(round(diam_px))))


ACOUSTIC = FamilyClassification(family=InstrumentFamily.ACOUSTIC, confidence=0.9, pixel_aspect=1.3,
                                f_hole_detected=False, soundhole_detected=True)


class TestFeatureScaleIsAValidator:

    @pytest.mark.parametrize("soundhole_mm", [94.12, 100.0, 60.0, 88.9])
    def test_feature_scale_never_changes_applied_scale(self, soundhole_mm):
        img = np.full((50, 50, 3), 255, np.uint8)
        fc = _soundhole(soundhole_mm / 0.5)
        pts_before = digest(fc.points_px)
        with_features = ScaleCalibrator().calibrate(img, family_classification=ACOUSTIC, feature_contours=[fc])
        without = ScaleCalibrator().calibrate(img)
        assert digest(fc.points_px) == pts_before
        assert with_features.mm_per_px == without.mm_per_px
        assert with_features.source != ScaleSource.FEATURE_SCALE
        [finding] = with_features.findings
        assert finding.guard == "C2_feature_scale"
        assert finding.suggested_transformation["operation"] == "scale"
        assert with_features.working.source == ScaleSource.FEATURE_SCALE

    def test_soundhole_pairs_only_with_soundhole_rows(self):
        """K5: a soundhole contour must not yield a bridge-length hypothesis."""
        cal = FeatureScaleCalibrator()
        hyps = cal._measure_from_contours([_soundhole(200.0)], ACOUSTIC)
        names = sorted(h.feature_name for h in hyps)
        assert names == ["auditorium_soundhole", "dreadnought_soundhole"]


# ─── G12: body height cap ─────────────────────────────────────────────────────

def _body_fc(length_mm, width_mm, mpp=0.5):
    pts = (body_outline_mm(length_mm, width_mm) / mpp).astype(np.int32).reshape(-1, 1, 2)
    x, y, w, h = cv2.boundingRect(pts)
    return FeatureContour(points_px=pts, feature_type=FeatureType.BODY_OUTLINE, bbox_px=(x, y, w, h))


class TestBodyHeightCapIsAValidator:

    @pytest.mark.parametrize("length_mm", [STRAT_L, 406.0 * 1.5])
    def test_cap_leaves_geometry_byte_identical(self, length_mm):
        fc = _body_fc(length_mm, STRAT_W)
        pts, bbox = digest(fc.points_px), fc.bbox_px
        finding = body_height_cap_finding(fc, "stratocaster", 0.5)
        assert digest(fc.points_px) == pts
        assert fc.bbox_px == bbox
        assert finding is not None

    def test_source_true_passes(self):
        finding = body_height_cap_finding(_body_fc(STRAT_L, STRAT_W), "stratocaster", 0.5)
        assert finding.verdict == "PASS"
        assert finding.suggested_transformation is None

    def test_too_tall_body_suggests_trim(self):
        finding = body_height_cap_finding(_body_fc(406.0 * 1.5, STRAT_W), "stratocaster", 0.5)
        assert finding.verdict == "WARN"
        st = finding.suggested_transformation
        assert st["operation"] == "trim_body_bottom"
        assert st["max_height_px"] == pytest.approx(406.0 * 1.2 / 0.5)

    def test_declared_trim_returns_new_contour_with_record(self):
        fc = _body_fc(406.0 * 1.5, STRAT_W)
        before = digest(fc.points_px)
        finding = body_height_cap_finding(fc, "stratocaster", 0.5)
        req = TransformationRequest(operation="trim_body_bottom",
                                    max_height_px=finding.suggested_transformation["max_height_px"],
                                    factor_source="suggested", finding_guard=finding.guard,
                                    reference=finding.suggested_transformation["reference"],
                                    reason=finding.suggested_transformation["reason"],
                                    requested_by="test")
        new_fc, record = apply_trim_transformation(fc, req)
        assert digest(fc.points_px) == before  # input untouched
        assert new_fc is not fc
        assert new_fc.bbox_px[3] <= req.max_height_px + 1
        assert record["applied"] is True
        assert record["input"]["geometry"]["BODY_OUTLINE"]
        assert record["provenance"] == {
            "operation": "trim_body_bottom", "factor_source": "suggested", "finding_guard": "G12_body_height_cap",
            "reference": req.reference, "reason": req.reason, "requested_by": "test"}


# ─── Transformer contract ─────────────────────────────────────────────────────

class TestScaleTransformer:

    def test_scale_returns_new_geometry_and_record(self):
        src = {"BODY_OUTLINE": [body_outline_mm(STRAT_L, STRAT_W)]}
        before = digest(src["BODY_OUTLINE"][0])
        req = TransformationRequest(operation="scale", factor=0.5, factor_source="user",
                                    reference="caliper 229.4 mm", reason="measured", requested_by="test")
        out, record = apply_scale_transformation(src, req, units_in="px")
        assert digest(src["BODY_OUTLINE"][0]) == before
        np.testing.assert_allclose(out["BODY_OUTLINE"][0], src["BODY_OUTLINE"][0] * 0.5)
        assert record["parameters"]["factor"] == 0.5
        assert record["input"]["units"] == "px"
        assert len(record["input"]["geometry"]["BODY_OUTLINE"][0]) == len(src["BODY_OUTLINE"][0])
        assert record["input"]["sha256"] != record["output"]["sha256"]
        assert set(record["provenance"]) == {"operation", "factor_source", "finding_guard", "reference",
                                             "reason", "requested_by"}

    @pytest.mark.parametrize("bad", [
        {"operation": "rotate", "factor": 1.1},
        {"operation": "scale", "factor": 0.0},
        {"operation": "scale", "factor": float("nan")},
        {"operation": "scale", "factor": 1.1, "factor_source": "suggested"},  # no finding_guard
        {"operation": "trim_body_bottom"},
        {"factor": 1.1},
    ])
    def test_invalid_requests_are_rejected(self, bad):
        with pytest.raises(ValueError):
            TransformationRequest.from_dict(bad)


# ─── G13: AI path ─────────────────────────────────────────────────────────────

class TestAIPath:

    @pytest.fixture()
    def benedetto_png(self, tmp_path):
        p = tmp_path / "benedetto.png"
        cv2.imwrite(str(p), render_page(BENEDETTO_L, BENEDETTO_W, 0.5))
        return p

    def _run(self, vectorizer, png, out, **kw):
        out.mkdir(exist_ok=True)
        return vectorizer.extract(str(png), output_dir=str(out), source_type="ai",
                                  export_svg=True, export_dxf=False, **kw)

    def test_spec_does_not_rescale_output(self, vectorizer, benedetto_png, tmp_path):
        with_spec = self._run(vectorizer, benedetto_png, tmp_path / "a", spec_name="benedetto_17")
        without = self._run(vectorizer, benedetto_png, tmp_path / "b")
        assert np.array_equal(svg_points(with_spec.output_svg), svg_points(without.output_svg))
        assert with_spec.calibration.source == ScaleSource.NONE
        assert with_spec.body_dimensions_mm == (0.0, 0.0)
        [finding] = with_spec.findings
        assert finding.guard == "G13_ai_spec_scale" and finding.verdict == "WARN"
        # the former silent Benedetto control (x0.9157 vs source) is now only a suggestion
        assert finding.suggested_transformation["factor"] / 0.5 == pytest.approx(0.9157, abs=5e-4)
        assert with_spec.validation_passed is False
        assert with_spec.transformation is None

    def test_declared_scale_produces_recorded_new_artifact(self, vectorizer, benedetto_png, tmp_path):
        base = self._run(vectorizer, benedetto_png, tmp_path / "a", spec_name="benedetto_17")
        st = base.findings[0].suggested_transformation
        applied = self._run(vectorizer, benedetto_png, tmp_path / "b", spec_name="benedetto_17",
                            transformation={"operation": "scale", "factor": st["factor"],
                                            "factor_source": "suggested", "finding_guard": "G13_ai_spec_scale",
                                            "reference": st["reference"], "reason": st["reason"],
                                            "requested_by": "test"})
        rec = applied.transformation
        assert rec is not None
        assert rec["provenance"]["factor_source"] == "suggested"
        assert rec["provenance"]["requested_by"] == "test"
        assert rec["parameters"]["factor"] == st["factor"]
        in_pts = np.array(rec["input"]["geometry"]["BODY_OUTLINE"][0])
        np.testing.assert_allclose(in_pts, svg_points(base.output_svg), atol=0.01)
        np.testing.assert_allclose(svg_points(applied.output_svg), in_pts * st["factor"], atol=0.01)
        assert applied.calibration.source == ScaleSource.TRANSFORMATION
        h, w = applied.body_dimensions_mm
        assert max(h, w) == pytest.approx((in_pts.max(axis=0) - in_pts.min(axis=0)).max() * st["factor"])


# ─── C7 + G19: blueprint path ─────────────────────────────────────────────────

class TestBlueprintPath:

    def _run(self, vectorizer, src, out, **kw):
        out.mkdir(exist_ok=True)
        return vectorizer.extract(str(src), output_dir=str(out), source_type="blueprint",
                                  export_svg=True, export_dxf=True, **kw)

    @pytest.mark.parametrize("page", [(841.0, 1189.0), (594.0, 841.0)])
    def test_raster_scale_is_unknown_never_assumed(self, vectorizer, tmp_path, page):
        p = tmp_path / "sheet.png"
        cv2.imwrite(str(p), sheet_page(STRAT_L, STRAT_W, page))
        r = self._run(vectorizer, p, tmp_path / "o")
        assert r.calibration.source == ScaleSource.UNKNOWN
        assert r.body_dimensions_mm == (0.0, 0.0)
        assert r.output_dxf is None and r.export_blocked
        c7 = [f for f in r.findings if f.guard == "C7_sheet_scale"]
        assert c7 and c7[0].verdict == "BLOCK"
        # applying the A0 hypothesis reproduces the former silent A0 scale
        factor = c7[0].suggested_transformation["factor"]
        assert factor == pytest.approx(1189.0 / int(page[1] / 0.5))

    def test_declared_scale_enables_dxf_with_record(self, vectorizer, tmp_path):
        p = tmp_path / "sheet.png"
        cv2.imwrite(str(p), sheet_page(STRAT_L, STRAT_W, (841.0, 1189.0)))
        base = self._run(vectorizer, p, tmp_path / "a")
        st = next(f for f in base.findings if f.guard == "C7_sheet_scale").suggested_transformation
        r = self._run(vectorizer, p, tmp_path / "b",
                      transformation={"operation": "scale", "factor": st["factor"], "factor_source": "suggested",
                                      "finding_guard": "C7_sheet_scale", "reference": st["reference"],
                                      "reason": st["reason"], "requested_by": "test"})
        assert r.output_dxf and Path(r.output_dxf).exists()
        assert r.calibration.source == ScaleSource.TRANSFORMATION
        assert r.transformation["input"]["units"] == "px"
        np.testing.assert_allclose(svg_points(r.output_svg), svg_points(base.output_svg) * st["factor"], atol=0.01)

    def test_pdf_page_size_is_document_evidence(self, vectorizer, tmp_path):
        fitz = pytest.importorskip("fitz")
        pw, ph = 594.0, 841.0  # A1 page, drawing at 1:1
        pt = 72 / 25.4
        doc = fitz.open()
        page = doc.new_page(width=pw * pt, height=ph * pt)
        pts = body_outline_mm(STRAT_L, STRAT_W)
        pts[:, 0] += pw * 0.67 - STRAT_W / 2
        pts[:, 1] += (ph - STRAT_L) / 2
        poly = [fitz.Point(x * pt, (ph - y) * pt) for x, y in pts]
        page.draw_polyline(poly + [poly[0]], color=(0, 0, 0), width=1.2)
        p = tmp_path / "strat_a1.pdf"
        doc.save(str(p))
        doc.close()
        r = self._run(vectorizer, p, tmp_path / "o")
        assert r.calibration.source == ScaleSource.DOCUMENT_PAGE
        assert r.body_dimensions_mm[0] == pytest.approx(STRAT_L, rel=0.01)
        assert not any(f.verdict == "BLOCK" for f in r.findings)

    def test_size_band_rejection_is_a_reported_block(self, vectorizer, tmp_path):
        p = tmp_path / "uke.png"
        cv2.imwrite(str(p), sheet_page(240.0, 163.0, (841.0, 1189.0)))  # soprano ukulele, source-true
        r = self._run(vectorizer, p, tmp_path / "o")
        [g19] = [f for f in r.findings if f.guard == "G19_body_size_band"]
        assert g19.verdict == "BLOCK"
        largest = g19.measured["rejected"][0]
        # stroke width + morphological close/dilate add a few mm to the measured bbox
        assert largest["width_mm"] == pytest.approx(163.0, abs=8.0)
        assert largest["height_mm"] == pytest.approx(240.0, abs=8.0)


def test_size_band_values_unchanged():
    cfg = create_acoustic_body_config()
    assert (cfg.min_width_mm, cfg.max_width_mm, cfg.min_height_mm, cfg.max_height_mm, cfg.min_area_px) == (
        300.0, 700.0, 350.0, 750.0, 100000.0)


def test_light_line_band_reports_measured_size():
    img = sheet_page(322.0, 235.0, (841.0, 1189.0))  # Cosquin cuatro, source-true
    res = extract_body_from_image(img, 0.5, config=create_acoustic_body_config())
    assert not res.success
    assert any(abs(r["height_mm"] - 322.0) < 8.0 and abs(r["width_mm"] - 235.0) < 8.0
               for r in res.band_rejections)
    assert "largest candidate" in res.error_message
    assert res.band_mm["min_height_mm"] == 350.0
