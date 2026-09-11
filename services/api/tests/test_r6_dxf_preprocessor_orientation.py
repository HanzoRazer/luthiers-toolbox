"""
INV-037 P1-R6-U K2 — dxf_preprocessor.validate_dimensions is orientation-invariant.

Before R6 the spec's width range was always compared with the drawing's x-extent and the
height range with its y-extent, so the same body passed neck-up and failed neck-sideways
(stratocaster) or the reverse (flying_v, Zagorski). The range VALUES are unchanged; only
their binding to the drawing axes changed (interim measurement, not dimensional authority).

Inputs are source-true synthetic outlines built from each spec's own range midpoints, never
traced plan geometry.
"""

from __future__ import annotations

import io
import math

import ezdxf
import pytest

from app.routers.blueprint_cam import dxf_preprocessor as DP

SPECS = sorted(DP.INSTRUMENT_SPECS)
QUARTER_TURNS = [0, 90, 180, 270]


def _body(width_mm, height_mm, n=180):
    """Closed, asymmetric body-like outline whose bbox is exactly width x height."""
    pts = []
    for i in range(n):
        t = 2 * math.pi * i / n
        r = 1.0 + 0.12 * math.cos(2 * t) + 0.05 * math.sin(3 * t)
        pts.append((r * math.cos(t), r * math.sin(t)))
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return [((x - min(xs)) / (max(xs) - min(xs)) * width_mm, (y - min(ys)) / (max(ys) - min(ys)) * height_mm)
            for x, y in pts]


def _turn(points, degrees, mirror=False):
    out = []
    for x, y in points:
        if mirror:
            x = -x
        for _ in range(degrees // 90):
            x, y = -y, x
        out.append((x + 1000.0, y - 500.0))  # arbitrary placement: extents do not depend on it
    return out


def _dxf(points):
    doc = ezdxf.new("R2000")
    doc.modelspace().add_lwpolyline(points, close=True)
    s = io.StringIO()
    doc.write(s)
    return s.getvalue().encode("utf-8")


def _mid(r):
    return (r[0] + r[1]) / 2


def _spec_body(key, width_scale=1.0, height_scale=1.0):
    spec = DP.INSTRUMENT_SPECS[key]
    return _body(_mid(spec["expected_width_mm"]) * width_scale, _mid(spec["expected_height_mm"]) * height_scale)


def _measure(r):
    return (r.actual_width, r.actual_height, r.width_deviation_pct, r.height_deviation_pct)


@pytest.mark.parametrize("key", SPECS)
@pytest.mark.parametrize("scales", [(1.0, 1.0), (1.25, 1.0), (1.0, 0.8), (0.7, 1.3)])
def test_quarter_turns_and_mirror_give_the_same_verdict_and_measurement(key, scales):
    body = _spec_body(key, *scales)
    results = [DP.validate_dimensions(_dxf(_turn(body, d, m)), key) for d in QUARTER_TURNS for m in (False, True)]
    assert {r.valid for r in results} == {results[0].valid}
    for r in results[1:]:
        assert _measure(r) == pytest.approx(_measure(results[0]), abs=1e-9)


@pytest.mark.parametrize("key", SPECS)
def test_in_spec_body_passes_in_every_quarter_turn(key):
    body = _spec_body(key)
    for d in QUARTER_TURNS:
        r = DP.validate_dimensions(_dxf(_turn(body, d)), key)
        assert r.valid is True, (d, r.message)
        assert r.actual_width == pytest.approx(_mid(DP.INSTRUMENT_SPECS[key]["expected_width_mm"]))
        assert r.actual_height == pytest.approx(_mid(DP.INSTRUMENT_SPECS[key]["expected_height_mm"]))


@pytest.mark.parametrize("key", SPECS)
def test_raw_drawing_extents_and_binding_are_reported(key):
    body = _spec_body(key)
    up = DP.validate_dimensions(_dxf(_turn(body, 0)), key)
    side = DP.validate_dimensions(_dxf(_turn(body, 90)), key)
    assert (up.drawing_extent_x, up.drawing_extent_y) == pytest.approx((side.drawing_extent_y, side.drawing_extent_x))
    assert {up.width_range_on_drawing_axis, side.width_range_on_drawing_axis} == {"x", "y"}


def test_upright_in_spec_verdicts_are_unchanged():
    """A drawing whose x/y extents already fit the width/height ranges keeps the pre-R6 binding."""
    for key in SPECS:
        r = DP.validate_dimensions(_dxf(_spec_body(key)), key)
        assert r.valid and r.width_range_on_drawing_axis == "x"
        assert (r.actual_width, r.actual_height) == pytest.approx((r.drawing_extent_x, r.drawing_extent_y))


def test_out_of_spec_body_fails_in_every_orientation():
    body = _body(600.0, 400.0)
    verdicts = {DP.validate_dimensions(_dxf(_turn(body, d)), "les_paul").valid for d in QUARTER_TURNS}
    assert verdicts == {False}


def test_census_rows_neck_up_and_neck_side_agree():
    """Stage 2 G8 rows: a W x L rectangle neck-up and neck-sideways must get one verdict."""
    for key in SPECS:
        spec = DP.INSTRUMENT_SPECS[key]
        w, h = _mid(spec["expected_width_mm"]), _mid(spec["expected_height_mm"])
        up = DP.validate_dimensions(_dxf([(0, 0), (w, 0), (w, h), (0, h)]), key)
        side = DP.validate_dimensions(_dxf([(0, 0), (h, 0), (h, w), (0, w)]), key)
        assert up.valid is side.valid is True


def test_preprocess_reports_raw_bounds_and_binding():
    spec = DP.INSTRUMENT_SPECS["stratocaster"]
    w, h = _mid(spec["expected_width_mm"]), _mid(spec["expected_height_mm"])
    res = DP.preprocess_dxf(_dxf(_turn(_body(w, h), 90)), normalize_format=False, densify_curves=False,
                            instrument_type="stratocaster")
    dv = res.dimension_validation
    assert dv["valid"] is True
    assert dv["width_range_on_drawing_axis"] == "y"
    assert res.original_bounds_mm == pytest.approx((h, w))
    assert (dv["actual_width_mm"], dv["actual_height_mm"]) == pytest.approx((w, h))


def test_binding_is_marked_interim_not_authority():
    doc = DP._bind_ranges_to_extents.__doc__
    assert "INTERIM" in doc and "not instrument dimensional authority" in doc
