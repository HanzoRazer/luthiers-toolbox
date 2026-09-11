"""INV-037 P1-R5-L: validator / transformer separation in the Blueprint Reader.

Governing rule (owner ruling S2-G, 2026-09-11): a validator reports (PASS / WARN /
BLOCK) and never changes geometry; a scale change happens only through a declared
transformation, which returns a new artifact and carries provenance.

Inputs are synthetic, source-true bodies (a parametric outline, no plan geometry)
at the sizes the INV-037 guards census used for its controls.
"""

from __future__ import annotations

import base64
import math
import sys
import tempfile
from pathlib import Path

import cv2
import ezdxf
import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
BLUEPRINT_IMPORT = REPO_ROOT / "services" / "blueprint-import"
if str(BLUEPRINT_IMPORT) not in sys.path:
    sys.path.insert(0, str(BLUEPRINT_IMPORT))

import vectorizer_phase3 as V  # noqa: E402

from app.services.blueprint_clean import CleanupMode  # noqa: E402
from app.services.blueprint_orchestrator import BlueprintOrchestrator  # noqa: E402
from app.services.layer_builder import (  # noqa: E402
    SCALE_WARN,
    Layer,
    LayeredEntities,
    LayeredEntity,
    apply_scale_correction,
    assess_scale_correction,
)

DPI = 100
MPP = 25.4 / DPI

# Source-true (length, width) controls from the INV-037 guards census
BENEDETTO = (527.05, 431.8)  # owner-ruled source; spec body_length_mm 482.6 -> x0.9157
EXPLORER = (559.4, 440.2)  # Explorer-00, 1:1 measured; gate suggests x0.9496
STRAT = (458.79, 322.26)  # Fender 1962


@pytest.fixture(autouse=True)
def _no_vision_analyzer(monkeypatch):
    """Keep the Claude-vision scale pre-pass out of these runs (DPI scale only)."""
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("EMERGENT_LLM_KEY", raising=False)


# ─── Synthetic inputs ─────────────────────────────────────────────────────────

def _body_outline_mm(length_mm: float, width_mm: float, n: int = 240) -> np.ndarray:
    """Generic guitar-like closed outline whose bbox is exactly width x length."""
    def f(t):
        lower = 1.00 * math.exp(-((t - 0.30) / 0.22) ** 2)
        upper = 0.78 * math.exp(-((t - 0.76) / 0.16) ** 2)
        return max(lower, upper, 0.62 * math.exp(-((t - 0.55) / 0.30) ** 2))

    ts = np.linspace(0.0, 1.0, n // 2)
    hw = np.array([f(t) for t in ts]) * np.sin(np.pi * ts) ** 0.35
    hw = hw / hw.max() * (width_mm / 2.0)
    ys = ts * length_mm
    pts = np.concatenate([np.stack([hw, ys], axis=1), np.stack([-hw[::-1], ys[::-1]], axis=1)])
    pts[:, 0] = (pts[:, 0] - pts[:, 0].min()) / (pts[:, 0].max() - pts[:, 0].min()) * width_mm
    pts[:, 1] = (pts[:, 1] - pts[:, 1].min()) / (pts[:, 1].max() - pts[:, 1].min()) * length_mm
    return pts


def _page(length_mm: float, width_mm: float, mm_per_px: float = MPP, margin_mm: float = 60.0) -> np.ndarray:
    pts = _body_outline_mm(length_mm, width_mm)
    w_px = int(round((width_mm + 2 * margin_mm) / mm_per_px))
    h_px = int(round((length_mm + 2 * margin_mm) / mm_per_px))
    img = np.full((h_px, w_px, 3), 255, np.uint8)
    px = (pts + margin_mm) / mm_per_px
    px[:, 1] = h_px - px[:, 1]
    cv2.polylines(img, [np.round(px).astype(np.int32).reshape(-1, 1, 2)], True, (0, 0, 0), 3)
    return img


def _page_file(tmp: Path, name: str, dims) -> Path:
    path = tmp / f"{name}.png"
    cv2.imwrite(str(path), _page(*dims))
    return path


def _dxf_body_extent(data, layer_prefix: str = "BODY") -> tuple:
    """(width, length) of a DXF's BODY layer (or of every layer: prefix "")."""
    if isinstance(data, (bytes, bytearray)):
        with tempfile.NamedTemporaryFile(suffix=".dxf", delete=False) as fh:
            fh.write(data)
        try:
            doc = ezdxf.readfile(fh.name)
        finally:
            Path(fh.name).unlink()
    else:
        doc = ezdxf.readfile(str(data))
    xs, ys = [], []
    for e in doc.modelspace():
        if not e.dxf.layer.upper().startswith(layer_prefix):
            continue
        if e.dxftype() == "LINE":
            xs += [e.dxf.start.x, e.dxf.end.x]
            ys += [e.dxf.start.y, e.dxf.end.y]
        elif e.dxftype() == "LWPOLYLINE":
            for q in e.get_points():
                xs.append(q[0])
                ys.append(q[1])
    assert xs, f"no {layer_prefix or 'any'} geometry in DXF"
    return max(xs) - min(xs), max(ys) - min(ys)


def _rect_entities(width_mm: float, length_mm: float, mpp: float = 25.4 / 300) -> LayeredEntities:
    wpx, hpx = width_mm / mpp, length_mm / mpp
    rect = np.array([[[0, 0]], [[wpx, 0]], [[wpx, hpx]], [[0, hpx]]], dtype=np.float64)
    ent = LayeredEntity(contour=rect, layer=Layer.BODY, bbox=(0, 0, int(wpx), int(hpx)), area=wpx * hpx)
    return LayeredEntities(body=[ent], image_size=(int(wpx) + 10, int(hpx) + 10), mm_per_px=mpp)


def _contour_info(category, width_mm, length_mm):
    cnt = np.array([[[0, 0]], [[100, 0]], [[100, 200]], [[0, 200]]], dtype=np.int32)
    return V.ContourInfo(
        contour=cnt, category=category, width_mm=width_mm, height_mm=length_mm,
        area_px=20000.0, perimeter_px=600.0, circularity=0.5, aspect_ratio=0.5,
        point_count=4, bbox=(0, 0, 100, 200),
    )


def _snapshot(classified):
    return [(k, i.contour.tobytes(), i.width_mm, i.height_mm, i.bbox)
            for k, infos in classified.items() for i in infos]


# ─── Validator purity ─────────────────────────────────────────────────────────

class TestValidatorsNeverChangeGeometry:
    def test_spec_body_length_validator_reports_benedetto_control(self):
        le = _rect_entities(BENEDETTO[1], BENEDETTO[0])
        contour = le.body[0].contour
        before = contour.tobytes()

        finding = assess_scale_correction(le, "benedetto_17")

        assert le.body[0].contour is contour and contour.tobytes() == before
        assert finding.status == SCALE_WARN
        assert finding.suggested_factor == pytest.approx(482.6 / 527.05, abs=1e-4)
        assert finding.reference == "body_dimension_reference.json['benedetto_17'].body_length_mm"

    @pytest.mark.parametrize("width, length, spec, status, factor", [
        (EXPLORER[1], EXPLORER[0], "explorer", "BLOCK", 0.9496),
        (STRAT[1], STRAT[0], "stratocaster", "PASS", None),
        (600.0, 900.0, None, "BLOCK", 500 / 900),
        (80.0, 150.0, None, "BLOCK", 400 / 150),
    ])
    def test_scale_gate_reports_a_suggestion_only(self, width, length, spec, status, factor):
        classified = {V.ContourCategory.BODY_OUTLINE: [_contour_info(V.ContourCategory.BODY_OUTLINE, width, length)]}
        before = _snapshot(classified)

        finding = V.validate_scale_before_export(1.0, 1.0, classified, spec_name=spec)

        assert isinstance(finding, V.ScaleFinding)
        assert _snapshot(classified) == before
        assert finding.validator == "scale_gate" and finding.status == status
        if factor is None:
            assert finding.suggested_factor is None
        else:
            assert finding.suggested_factor == pytest.approx(factor, abs=1e-3)

    def test_feature_scale_detector_reports_a_suggestion_only(self):
        pocket = _contour_info(V.ContourCategory.NECK_POCKET, 55.9, 76.0)
        before = pocket.contour.tobytes()

        finding = V.ScaleDetector(1.0).assess([pocket], V.InstrumentType.ELECTRIC_GUITAR)

        assert pocket.contour.tobytes() == before and pocket.width_mm == 55.9
        assert finding.validator == "feature_scale" and finding.status == "WARN"
        assert finding.suggested_factor == pytest.approx(56.0 / 55.9, abs=1e-4)
        assert finding.reference == "REFERENCE_FEATURES:neck_pocket"

    def test_spec_estimate_does_not_replace_the_scale(self, tmp_path):
        page = _page_file(tmp_path, "strat", STRAT)
        vec = V.Phase3Vectorizer(dpi=DPI, dxf_version="R12")
        result = vec.extract(str(page), str(tmp_path / "out.dxf"),
                             instrument_type=V.InstrumentType.ELECTRIC_GUITAR, spec_name="stratocaster")

        assert vec.mm_per_px == pytest.approx(25.4 / DPI)
        spec_cal = [f for f in result.scale_findings if f.validator == "spec_calibration"]
        assert len(spec_cal) == 1 and spec_cal[0].status == "WARN"
        _, length = _dxf_body_extent(result.output_dxf)
        assert length == pytest.approx(STRAT[0], rel=0.01)


# ─── Transformer: declared, new artifact, provenance ──────────────────────────

class TestLayeredTransformer:
    def test_old_silent_call_shape_is_gone(self):
        with pytest.raises(TypeError):
            apply_scale_correction(_rect_entities(BENEDETTO[1], BENEDETTO[0]), "benedetto_17")

    def test_declared_transformation_returns_new_entities_and_provenance(self):
        le = _rect_entities(BENEDETTO[1], BENEDETTO[0])
        before = le.body[0].contour.tobytes()
        finding = assess_scale_correction(le, "benedetto_17")

        out, t = apply_scale_correction(
            le, factor=finding.suggested_factor, source="finding:spec_body_length",
            reason=finding.reason, requested_by="pytest", reference=finding.reference,
        )

        assert out is not le and le.body[0].contour.tobytes() == before
        assert t.operation == "uniform_scale_body_layer"
        assert t.factor == finding.suggested_factor
        assert (t.source, t.requested_by, t.reference) == (
            "finding:spec_body_length", "pytest", finding.reference)
        assert t.reason == finding.reason
        assert t.input["body_extent_mm"][1] == pytest.approx(BENEDETTO[0], abs=0.2)
        assert t.output["body_extent_mm"][1] == pytest.approx(482.6, abs=0.2)

    @pytest.mark.parametrize("factor", [0.0, -1.0, float("nan"), float("inf")])
    def test_invalid_factor_is_refused(self, factor):
        with pytest.raises(ValueError):
            apply_scale_correction(_rect_entities(300, 400), factor=factor, source="user",
                                   reason="t", requested_by="pytest")


class TestPhase3Transformation:
    def test_k4_truthful_fields_on_a_run_that_suggests_a_rescale(self, tmp_path):
        page = _page_file(tmp_path, "explorer", EXPLORER)
        r = V.extract_guitar_blueprint(str(page), str(tmp_path), instrument_type="electric",
                                       spec_name="explorer", dpi=DPI)

        _, length = _dxf_body_extent(r["dxf"])
        assert length == pytest.approx(EXPLORER[0], rel=0.01)  # not rescaled
        assert r["scale_factor"] == 1.0
        assert r["scale_source"] == "dpi"
        assert r["validation_passed"] is False
        assert r["scale_transformation"] is None
        gate = [f for f in r["scale_findings"] if f["validator"] == "scale_gate"]
        assert len(gate) == 1 and gate[0]["status"] == "BLOCK"
        assert gate[0]["suggested_factor"] == pytest.approx(0.9496, abs=0.005)
        spec_cal = [f for f in r["scale_findings"] if f["validator"] == "spec_calibration"]
        assert spec_cal and spec_cal[0]["suggested_factor"] == pytest.approx(0.83, abs=0.01)
        assert any(w.startswith("[scale_gate] BLOCK") for w in r["warnings"])

    def test_declared_transformation_keeps_input_and_records_provenance(self, tmp_path):
        page = _page_file(tmp_path, "explorer", EXPLORER)
        req = V.ScaleTransformRequest(apply="scale_gate", reason="apply gate suggestion", requested_by="pytest")
        r = V.extract_guitar_blueprint(str(page), str(tmp_path), instrument_type="electric",
                                       spec_name="explorer", dpi=DPI, scale_transform=req)

        t = r["scale_transformation"]
        assert t is not None
        assert (t["operation"], t["source"], t["requested_by"], t["reason"]) == (
            "uniform_scale", "finding:scale_gate", "pytest", "apply gate suggestion")
        assert t["reference"] == "INSTRUMENT_SPECS['explorer'] range midpoints"
        assert t["factor"] == pytest.approx(0.9496, abs=0.005)
        assert t["input"]["dxf"] != r["dxf"] and Path(t["input"]["dxf"]).is_file()
        assert t["output"]["dxf"] == r["dxf"]
        _, in_len = _dxf_body_extent(t["input"]["dxf"])
        _, out_len = _dxf_body_extent(r["dxf"])
        assert in_len == pytest.approx(EXPLORER[0], rel=0.01)
        assert out_len == pytest.approx(in_len * t["factor"], rel=1e-3)
        assert r["scale_factor"] == pytest.approx(t["factor"])
        assert r["scale_source"] == "declared_transformation:finding:scale_gate"
        assert [f["subject"] for f in r["scale_findings"]].count("transformed_output") == 1

    def test_user_factor_transformation(self, tmp_path):
        page = _page_file(tmp_path, "strat", STRAT)
        req = V.ScaleTransformRequest(apply="user", factor=2.0, requested_by="pytest")
        r = V.extract_guitar_blueprint(str(page), str(tmp_path), instrument_type="electric",
                                       dpi=DPI, scale_transform=req)

        t = r["scale_transformation"]
        assert (t["source"], t["factor"], t["reason"]) == ("user", 2.0, "user-given factor")
        _, in_len = _dxf_body_extent(t["input"]["dxf"])
        _, out_len = _dxf_body_extent(r["dxf"])
        assert out_len == pytest.approx(2.0 * in_len, rel=1e-3)

    def test_unresolvable_request_is_refused_and_changes_nothing(self, tmp_path):
        page = _page_file(tmp_path, "strat", STRAT)
        req = V.ScaleTransformRequest(apply="feature_scale", requested_by="pytest")
        r = V.extract_guitar_blueprint(str(page), str(tmp_path), instrument_type="electric",
                                       dpi=DPI, scale_transform=req)

        assert r["scale_transformation"] is None and r["scale_factor"] == 1.0
        assert r["validation_passed"] is False
        refused = [f for f in r["scale_findings"] if f["validator"] == "scale_transform"]
        assert refused and refused[0]["status"] == "BLOCK"
        _, length = _dxf_body_extent(r["dxf"])
        assert length == pytest.approx(STRAT[0], rel=0.01)


# ─── Per route: no unrecorded scale change ────────────────────────────────────

@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient
    from app.main import app
    return TestClient(app)


def _png(dims) -> bytes:
    ok, enc = cv2.imencode(".png", _page(*dims))
    assert ok
    return enc.tobytes()


class TestRoutes:
    @pytest.mark.parametrize("spec, dims", [
        (None, STRAT), ("stratocaster", STRAT), ("explorer", EXPLORER),
    ])
    def test_phase3_route_returns_unscaled_geometry(self, client, spec, dims):
        form = {"instrument_type": "electric", "dpi": str(DPI), "return_dxf": "true"}
        if spec:
            form["spec_name"] = spec
        r = client.post("/api/blueprint/phase3/vectorize",
                        files={"file": ("in.png", _png(dims), "image/png")}, data=form)
        assert r.status_code == 200
        _, length = _dxf_body_extent(r.content)
        assert length == pytest.approx(dims[0], rel=0.01)

    def test_phase3_route_k4_fields(self, client):
        form = {"instrument_type": "electric", "dpi": str(DPI), "spec_name": "explorer"}
        r = client.post("/api/blueprint/phase3/vectorize",
                        files={"file": ("in.png", _png(EXPLORER), "image/png")}, data=form)
        j = r.json()
        assert j["validation_passed"] is False
        assert j["scale_source"] == "dpi"
        assert max(j["body_size_mm"].values()) == pytest.approx(EXPLORER[0], rel=0.01)

    def _layered(self, client, dims, **extra):
        png = _png(dims)
        height_mm = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR).shape[0] * MPP
        form = {"mode": "layered_dual_pass", "target_height_mm": str(height_mm)}
        form.update({k: str(v).lower() if isinstance(v, bool) else str(v) for k, v in extra.items()})
        r = client.post("/api/blueprint/vectorize", files={"file": ("in.png", png, "image/png")}, data=form)
        assert r.status_code == 200
        j = r.json()
        return j, _dxf_body_extent(base64.b64decode(j["artifacts"]["dxf"]["base64"]))

    def test_layered_spec_is_reported_not_applied(self, client):
        j, (_, length) = self._layered(client, BENEDETTO, spec_name="benedetto_17")
        assert length == pytest.approx(BENEDETTO[0], rel=0.01)
        scale = j["metrics"]["scale"]
        assert scale["transformation"] is None
        assert scale["source"] == "target_height_mm"
        finding = [f for f in scale["findings"] if f["validator"] == "spec_body_length"][0]
        assert finding["status"] == "WARN"
        assert finding["suggested_factor"] == pytest.approx(0.9157, abs=0.005)

    def test_layered_declared_transformation_carries_input_and_provenance(self, client):
        j, (_, length) = self._layered(client, BENEDETTO, spec_name="benedetto_17",
                                       apply_suggested_scale=True, scale_reason="use spec")
        t = j["metrics"]["scale"]["transformation"]
        assert t is not None
        assert (t["source"], t["requested_by"], t["reason"]) == (
            "finding:spec_body_length", "request:apply_suggested_scale", "use spec")
        assert t["reference"] == "body_dimension_reference.json['benedetto_17'].body_length_mm"
        assert length == pytest.approx(482.6, rel=0.01)
        _, in_len = _dxf_body_extent(base64.b64decode(t["input"]["dxf_base64"]))
        assert in_len == pytest.approx(BENEDETTO[0], rel=0.01)
        assert length == pytest.approx(in_len * t["factor"], rel=0.01)
        assert j["metrics"]["scale"]["source"] == "declared_transformation:finding:spec_body_length"

    def test_target_height_default_is_reported(self, client):
        r = client.post("/api/blueprint/vectorize",
                        files={"file": ("in.png", _png(STRAT), "image/png")},
                        data={"mode": "layered_dual_pass"})
        scale = r.json()["metrics"]["scale"]
        assert scale["source"] == "target_height_mm_default"
        assumed = [f for f in scale["findings"] if f["validator"] == "target_height_assumption"]
        assert assumed and assumed[0]["status"] == "WARN"
        assert any(w.startswith("[target_height_assumption] WARN") for w in r.json()["warnings"])


class TestCamReadyOrchestrator:
    """cam_ready_r2000 needs auth at the route; the orchestrator is the shared boundary.

    The page is drawn at 100 dpi and cam_ready reads it at 400 dpi, so the export is
    a quarter size: the generic gate BLOCKs and suggests a factor.
    """

    def _run(self, **kw):
        res = BlueprintOrchestrator().process_file(
            file_bytes=_png(STRAT), filename="in.png", mode=CleanupMode.CAM_READY_R2000, **kw)
        d = res.to_response_dict()
        return d, _dxf_body_extent(base64.b64decode(d["artifacts"]["dxf"]["base64"]), "")

    def test_no_declaration_no_scale_change(self):
        d, (_, length) = self._run()
        assert length == pytest.approx(STRAT[0] / 4, rel=0.01)
        scale = d["metrics"]["scale"]
        assert scale["transformation"] is None and scale["source"] == "dpi"
        gate = [f for f in scale["findings"] if f["validator"] == "scale_gate"][0]
        assert gate["status"] == "BLOCK" and gate["suggested_factor"] > 1

    def test_declared_transformation_is_recorded(self):
        d, (_, length) = self._run(apply_suggested_scale=True)
        t = d["metrics"]["scale"]["transformation"]
        assert t is not None and t["source"] == "finding:scale_gate"
        assert t["requested_by"] == "request:apply_suggested_scale"
        _, in_len = _dxf_body_extent(base64.b64decode(t["input"]["dxf_base64"]), "")
        assert in_len == pytest.approx(STRAT[0] / 4, rel=0.01)
        assert length == pytest.approx(in_len * t["factor"], rel=1e-3)
