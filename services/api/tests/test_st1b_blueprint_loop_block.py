"""ST-1b witness: the six shipped blueprint and vectorizer handlers, measured.

Same question as ``test_st1_no_loop_block.py`` (ST-1a): while one of these
requests runs, how long does ``/health`` wait? All six are ``async def`` with
no real await, so each holds the event loop for as long as its work takes.
What differs is how long that is, measured here with real blueprint files
from ``docs/archive/instrument_references``:

* two do seconds of image processing and freeze the server for all of it
  (S-03, open): strict xfail on ``LoopBlocked`` only;
* two finish in well under the 0.2 s limit the plan set for conversion;
* two are disabled stubs that answer 501 without doing any work.

Nothing is converted here. A strict-xfail test that starts passing means the
handler was fixed, and its marker must be removed in the same change.
"""
from __future__ import annotations

import base64
import json
from pathlib import Path

import pytest

from _loop_block_probe import worst_health_wait_during

API_ROOT = Path(__file__).resolve().parents[1]
REFERENCES = API_ROOT.parents[1] / "docs" / "archive" / "instrument_references"
BLUEPRINT_JPG = REFERENCES / "daquisto" / "DAquisto-Measurements-2.jpg"
BLUEPRINT_PDF = REFERENCES / "fender_stratocaster" / "Strat-Body-Front.pdf"

MIN_SLOW_S = 1.0          # a blocking case shorter than this cannot be judged
BLOCKED_SHARE = 0.5       # /health waiting for over half the request = blocked
MAX_FAST_WAIT_S = 0.5     # fast handlers; the plan's conversion limit is 0.2 s
NOT_RUNNABLE = (501, 503)

SIX_HANDLERS = (
    "app.routers.blueprint.calibration_router:calibrate_blueprint",
    "app.routers.blueprint.calibration_router:manual_calibrate",
    "app.routers.blueprint.phase1_router:export_to_svg",
    "app.routers.blueprint.phase2_router:vectorize_geometry",
    "app.routers.blueprint.phase3_router:vectorize_blueprint",
    "app.routers.photo_vectorizer_router:extract_from_photo",
)


class LoopBlocked(AssertionError):
    """/health waited behind the request: the handler held the event loop."""


@pytest.fixture(scope="module")
def app():
    from app.main import app as real_app

    return real_app


@pytest.fixture(scope="module")
def jpg() -> bytes:
    return BLUEPRINT_JPG.read_bytes()


@pytest.fixture(scope="module")
def pdf() -> bytes:
    return BLUEPRINT_PDF.read_bytes()


def _image(jpg: bytes) -> dict:
    return {"file": ("blueprint.jpg", jpg, "image/jpeg")}


def _judge_slow(r: dict) -> None:
    """Raise LoopBlocked when /health waited for most of a request long enough to judge."""
    if r["slow_status"] in NOT_RUNNABLE:
        pytest.skip(f"pipeline not installed here (HTTP {r['slow_status']}): nothing measured")
    assert r["slow_status"] == 200, f"request failed with HTTP {r['slow_status']}; the handler was not exercised"
    assert r["health_status"] == 200
    if r["slow_s"] < MIN_SLOW_S:
        pytest.skip(f"request took {r['slow_s']:.2f} s here, under {MIN_SLOW_S} s: too short to judge")
    if r["health_s"] > BLOCKED_SHARE * r["slow_s"]:
        raise LoopBlocked(f"/health waited {r['health_s']:.2f} s of a {r['slow_s']:.2f} s request")


# ---- S-03: the two that freeze the server ----------------------------------

@pytest.mark.xfail(strict=True, raises=LoopBlocked,
                   reason="S-03 open: phase3 vectorize runs on the event loop. Runtime fix is a separate PR")
def test_phase3_vectorize_does_not_block_health(app, pdf):
    _judge_slow(worst_health_wait_during(
        app, "POST", "/api/blueprint/phase3/vectorize",
        files={"file": ("blueprint.pdf", pdf, "application/pdf")}, data={"dpi": "200"},
    ))


@pytest.mark.xfail(strict=True, raises=LoopBlocked,
                   reason="S-03 open: photo extract runs on the event loop. Runtime fix is a separate PR")
def test_photo_extract_does_not_block_health(app, jpg):
    _judge_slow(worst_health_wait_during(
        app, "POST", "/api/vectorizer/extract",
        json={"image_b64": base64.b64encode(jpg).decode(), "media_type": "image/jpeg"},
    ))


# ---- the two that are fast --------------------------------------------------

def _best_fast_wait(app, url: str, **kw) -> float:
    """Smallest /health wait over three requests, after one warm-up. All must succeed."""
    worst_health_wait_during(app, "POST", url, **kw)
    waits = []
    for _ in range(3):
        r = worst_health_wait_during(app, "POST", url, **kw)
        assert r["slow_status"] == 200, f"{url} answered HTTP {r['slow_status']}"
        waits.append(r["health_s"])
    return min(waits)


def test_manual_calibration_is_fast(app, jpg):
    points = dict(point1_x="10", point1_y="10", point2_x="400", point2_y="10", real_dimension="100")
    assert _best_fast_wait(app, "/api/blueprint/calibrate/manual", files=_image(jpg), data=points) <= MAX_FAST_WAIT_S


@pytest.mark.parametrize("method", ["paper", "scale", "body_heuristic"])
def test_calibration_is_fast(app, jpg, method):
    data = {"prefer_method": method, "known_scale_length": "25.5"}
    assert _best_fast_wait(app, "/api/blueprint/calibrate", files=_image(jpg), data=data) <= MAX_FAST_WAIT_S


# ---- the two that are disabled stubs ----------------------------------------

def test_vectorize_geometry_is_a_relocated_stub(app, jpg):
    r = worst_health_wait_during(app, "POST", "/api/blueprint/vectorize-geometry", files=_image(jpg))
    assert r["slow_status"] == 501 and r["health_s"] <= MAX_FAST_WAIT_S


def test_to_svg_answers_501_because_its_module_is_not_in_the_repo(app):
    from app.routers.blueprint import constants

    assert constants.VECTORIZER_AVAILABLE is False
    assert not (constants.BLUEPRINT_SERVICE_PATH / "vectorizer.py").exists()
    body = {"analysis_data": {"dimensions": [], "scale": "1:1"}, "format": "svg",
            "scale_correction": 1.0, "width_mm": 300, "height_mm": 200}
    r = worst_health_wait_during(app, "POST", "/api/blueprint/to-svg", json=body)
    assert r["slow_status"] == 501 and r["health_s"] <= MAX_FAST_WAIT_S


# ---- static cover for all six ------------------------------------------------

def test_all_six_are_in_the_async_handler_baseline():
    """Timing covers two; the ratchet baseline names all six, so none can be lost."""
    baseline = json.loads((API_ROOT / "app" / "ci" / "async_handlers_baseline.json").read_text(encoding="utf-8"))
    entries = set(baseline if isinstance(baseline, list) else baseline.get("handlers", baseline.get("violations", [])))
    assert [h for h in SIX_HANDLERS if h not in entries] == []


def test_fixtures_are_real_repo_files():
    assert BLUEPRINT_JPG.stat().st_size > 50_000 and BLUEPRINT_PDF.stat().st_size > 20_000
