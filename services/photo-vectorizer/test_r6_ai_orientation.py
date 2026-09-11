"""
INV-037 R6-U K6 — the photo AI path takes orientation from the image, never from the spec.

Before R6 the AI path rotated the image by 90 degrees whenever the image frame's
landscape/portrait flag differed from the spec's width/length flag, and then compared the
shape's y/x aspect with the spec's length/width. A square AI canvas (always "portrait")
therefore gave a different verdict and suggested scale for the same body turned 90 degrees,
and a portrait Stratocaster image was rotated sideways because the spec table lists a lower
bout (408) larger than the length (406).

Now the image is never rotated, and the spec is compared in an extent-rank frame (an INTERIM
geometric measurement, not dimensional authority). Inputs are source-true synthetic outlines.
"""

from __future__ import annotations

import copy

import cv2
import numpy as np
import pytest

from photo_vectorizer_v2 import PhotoVectorizerV2, _load_ai_specs
from test_r5_validator_transformer import (
    BENEDETTO_L,
    BENEDETTO_W,
    STRAT_L,
    STRAT_W,
    body_outline_mm,
    render_page,
    svg_points,
)


def square_page(length_mm, width_mm, mm_per_px=0.5, margin_mm=60.0):
    """Filled body centred on a square canvas (the common AI-render frame)."""
    pts = body_outline_mm(length_mm, width_mm)
    side_mm = max(length_mm, width_mm) + 2 * margin_mm
    n = int(round(side_mm / mm_per_px))
    img = np.full((n, n, 3), 255, np.uint8)
    px = (pts + np.array([(side_mm - width_mm) / 2, (side_mm - length_mm) / 2])) / mm_per_px
    px[:, 1] = n - px[:, 1]
    cv2.fillPoly(img, [np.round(px).astype(np.int32).reshape(-1, 1, 2)], (0, 0, 0))
    return img


@pytest.fixture(scope="module")
def vectorizer():
    return PhotoVectorizerV2()


def _run(vectorizer, img, tmp_path, name, **kw):
    src = tmp_path / f"{name}.png"
    cv2.imwrite(str(src), np.ascontiguousarray(img))
    out = tmp_path / f"{name}_out"
    out.mkdir(exist_ok=True)
    return vectorizer.extract(str(src), output_dir=str(out), source_type="ai",
                              export_svg=True, export_dxf=False, **kw)


def _g13(result):
    [finding] = [f for f in result.findings if f.guard == "G13_ai_spec_scale"]
    return finding


@pytest.mark.parametrize("spec_name,length,width", [
    ("benedetto_17", 482.6, 431.8),        # body drawn at the spec's own dimensions: aspect passes
    ("stratocaster", STRAT_L, STRAT_W),    # source-true strat against the table's 406 x 408: aspect fails
])
def test_quarter_turns_give_the_same_verdict_and_measured_length(vectorizer, tmp_path, spec_name, length, width):
    base = square_page(length, width)
    findings = [_g13(_run(vectorizer, np.rot90(base, k), tmp_path, f"{spec_name}_{k}", spec_name=spec_name))
                for k in range(4)]
    ref = findings[0]
    # Tolerance = the extractor's own approxPolyDP epsilon (0.2 % of arc length, ~6 px here),
    # whose vertex choice depends on the contour start point; the pre-R6 spread was ~20 % aspect.
    for f in findings:  # pre-existing fields first: this is the pre-R6 reproduction
        assert f.verdict == ref.verdict
        assert f.measured["aspect_validation_passed"] is ref.measured["aspect_validation_passed"]
        assert f.measured["aspect_error_pct"] == pytest.approx(ref.measured["aspect_error_pct"], abs=1.0)
        assert f.suggested_transformation["factor"] == pytest.approx(
            ref.suggested_transformation["factor"], rel=1e-2)
    for f in findings:
        assert f.measured["measurement"]["extent_long_px"] == pytest.approx(
            ref.measured["measurement"]["extent_long_px"], rel=1e-2)
    assert [f.measured["measurement"]["long_extent_image_axis"] for f in findings] == ["y", "x", "y", "x"]
    if spec_name == "benedetto_17":
        assert ref.measured["aspect_validation_passed"] is True


def test_spec_never_rotates_the_output(vectorizer, tmp_path):
    """A portrait strat image keeps its orientation under the strat spec (406 length < 408 width)."""
    img = render_page(STRAT_L, STRAT_W, 0.5)
    with_spec = _run(vectorizer, img, tmp_path, "with", spec_name="stratocaster")
    without = _run(vectorizer, img, tmp_path, "without")
    assert np.array_equal(svg_points(with_spec.output_svg), svg_points(without.output_svg))
    assert not any("rotat" in w.lower() for w in with_spec.warnings)
    m = _g13(with_spec).measured["measurement"]
    assert m["long_extent_image_axis"] == "y" and m["spec_long_is"] == "width"


def test_upright_benedetto_suggestion_is_unchanged(vectorizer, tmp_path):
    """Portrait image, portrait spec: the frame is the image frame, so the R5 witness still holds."""
    f = _g13(_run(vectorizer, render_page(BENEDETTO_L, BENEDETTO_W, 0.5), tmp_path, "b", spec_name="benedetto_17"))
    assert f.suggested_transformation["factor"] / 0.5 == pytest.approx(0.9157, abs=5e-4)
    assert f.measured["measurement"]["long_extent_image_axis"] == "y"


def test_measurement_is_interim_and_never_written_to_a_spec(vectorizer, tmp_path):
    before = copy.deepcopy(_load_ai_specs())
    r = _run(vectorizer, np.rot90(square_page(482.6, 431.8), 1), tmp_path, "i", spec_name="benedetto_17")
    assert _load_ai_specs() == before
    assert r.body_dimensions_mm == (0.0, 0.0)
    method = _g13(r).measured["measurement"]["method"]
    assert "INTERIM" in method and "not instrument dimensional authority" in method
