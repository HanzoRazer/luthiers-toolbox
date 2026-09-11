"""
R7A.3 (INV-037 XFER-037-05): the soundhole centre x lies on the outline centreline
(bounding-box centre x), not on the vertex mean, which drifts with uneven vertex density.

The y rule (30% of body length from min_y) is out of scope (Phase 2) and must be unchanged.
"""

import pytest

from app.generators import acoustic_body_generator as abg
from app.generators.acoustic_body_generator import AcousticBodyGenerator, AcousticBodyStyle


def _subdivide(a, b, n):
    return [(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n) for i in range(n)]


def _symmetric_outline_dense_on_right():
    """Hexagon-like outline symmetric about x=100; the right half has 20x the vertices."""
    right = [(100.0, 0.0), (150.0, 50.0), (160.0, 150.0), (150.0, 250.0), (100.0, 300.0)]
    left = [(50.0, 250.0), (40.0, 150.0), (50.0, 50.0)]
    pts = []
    for a, b in zip(right, right[1:]):
        pts.extend(_subdivide(a, b, 20))
    pts.append(right[-1])
    pts.extend(left)
    return pts


def _pre_fix_y_rule(bbox):
    return bbox["min_y"] + (bbox["max_y"] - bbox["min_y"]) * 0.30


def test_soundhole_x_on_centreline_with_uneven_vertex_density(monkeypatch):
    outline = _symmetric_outline_dense_on_right()
    monkeypatch.setattr(abg, "get_body_outline", lambda *a, **k: list(outline))

    result = AcousticBodyGenerator.from_style("dreadnought").generate_outline()

    # Precondition: the vertex mean is pulled off the axis by the dense right half.
    assert result.centroid[0] > 110.0
    assert result.soundhole_center[0] == pytest.approx(100.0)


def test_soundhole_y_rule_unchanged_on_synthetic_outline(monkeypatch):
    outline = _symmetric_outline_dense_on_right()
    monkeypatch.setattr(abg, "get_body_outline", lambda *a, **k: list(outline))

    result = AcousticBodyGenerator.from_style("dreadnought").generate_outline()

    assert result.soundhole_center[1] == _pre_fix_y_rule(result.bounding_box)
    assert result.soundhole_center[1] == 0.0 + 300.0 * 0.30


@pytest.mark.parametrize("style", list(AcousticBodyStyle))
def test_real_styles_soundhole_x_is_bbox_centre_and_y_rule_unchanged(style):
    result = AcousticBodyGenerator.from_style(style).generate_outline()
    bbox = result.bounding_box

    assert result.soundhole_center[0] == pytest.approx((bbox["min_x"] + bbox["max_x"]) / 2)
    # Exact equality: the y rule is not touched by R7A.3.
    assert result.soundhole_center[1] == _pre_fix_y_rule(bbox)


def test_centroid_field_is_still_the_vertex_mean(monkeypatch):
    """R7A.3 changes only the soundhole x; the reported centroid is unchanged."""
    outline = _symmetric_outline_dense_on_right()
    monkeypatch.setattr(abg, "get_body_outline", lambda *a, **k: list(outline))

    result = AcousticBodyGenerator.from_style("dreadnought").generate_outline()

    xs = [p[0] for p in outline]
    ys = [p[1] for p in outline]
    assert result.centroid == (sum(xs) / len(xs), sum(ys) / len(ys))
