"""ST-1b witness: the six shipped blueprint and vectorizer handlers, measured.

Same question as ``test_st1_no_loop_block.py`` (ST-1a): while one of these
requests runs, how long does ``/health`` wait? All six are ``async def`` with
no real await, so each holds the event loop for as long as its work takes.
What differs is how long that is, measured here with real blueprint files
from ``docs/archive/instrument_references``:

* two do seconds of image processing and freeze the server for all of it
  (S-03, open): strict xfail on ``LoopBlocked`` only;
* two are fast: measured locally at 0.03 to 0.09 s of ``/health`` wait, under
  the 0.2 s conversion criterion. CI asserts only a looser smoke ceiling;
* two are disabled stubs that answer 501 without doing any work.

Nothing is converted here. A strict-xfail test that starts passing means the
handler was fixed, and its marker must be removed in the same change.

Three different times appear below. They are not interchangeable:

* **request time** (``slow_s``): how long the handler's own request took.
* **/health wait** (``health_s``): the longest a concurrent ``/health`` waited,
  sampled every 20 ms for the life of that request.
* **the conversion criterion** (0.2 s of ``/health`` wait): the handoff's rule
  for which handlers must be converted. It is the plan's number, not a CI
  assertion in this file.

Passing the fast-handler smoke checks (``/health`` wait at most 0.5 s) does NOT
establish compliance with the 0.2 s conversion criterion. Each check logs the
wait it measured and whether that was under 0.2 s, so the run shows it.
"""
from __future__ import annotations

import base64
import json
import logging
from pathlib import Path

import pytest

from _loop_block_probe import worst_health_wait_during

API_ROOT = Path(__file__).resolve().parents[1]
REFERENCES = API_ROOT.parents[1] / "docs" / "archive" / "instrument_references"
BLUEPRINT_JPG = REFERENCES / "daquisto" / "DAquisto-Measurements-2.jpg"
BLUEPRINT_PDF = REFERENCES / "fender_stratocaster" / "Strat-Body-Front.pdf"

log = logging.getLogger("st1b")

# The handoff's rule (PR-E step 2): convert a handler when /health waits longer
# than this while it runs. Measures: /health wait. Decides: which handlers the
# runtime fix must convert. Not asserted against the fast handlers on CI.
CONVERSION_CRITERION_HEALTH_WAIT_S = 0.2

# Witness eligibility. Measures: request time. Decides: whether a run can be
# used as a blocking witness at all. A shorter request is skipped, not judged.
MIN_JUDGEABLE_REQUEST_S = 0.5

# Blocking verdict. Measures: /health wait as a share of request time. Decides:
# LoopBlocked. Unchanged by the renames in this file.
BLOCKED_SHARE = 0.5

# CI smoke ceiling for the fast handlers and the stubs. Measures: /health wait.
# Decides: only that the route did not stall a shared runner. It is looser than
# the conversion criterion on purpose (runner noise); passing here does NOT
# show the handler meets CONVERSION_CRITERION_HEALTH_WAIT_S.
SMOKE_MAX_HEALTH_WAIT_S = 0.5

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
    log.info("ST1B witness: HTTP %s, request %.2f s, /health wait %.2f s",
             r["slow_status"], r["slow_s"], r["health_s"])
    if r["slow_status"] in NOT_RUNNABLE:
        pytest.skip(f"pipeline not installed here (HTTP {r['slow_status']}): nothing measured")
    assert r["slow_status"] == 200, f"request failed with HTTP {r['slow_status']}; the handler was not exercised"
    assert r["health_status"] == 200
    if r["slow_s"] < MIN_JUDGEABLE_REQUEST_S:
        pytest.skip(f"request took {r['slow_s']:.2f} s here, under {MIN_JUDGEABLE_REQUEST_S} s: too short to judge")
    if r["health_s"] > BLOCKED_SHARE * r["slow_s"]:
        log.info("ST1B witness verdict: LoopBlocked")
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


def test_a_blocked_verdict_always_exceeds_the_conversion_criterion():
    """The smallest /health wait that can raise LoopBlocked is over the 0.2 s criterion."""
    assert BLOCKED_SHARE * MIN_JUDGEABLE_REQUEST_S > CONVERSION_CRITERION_HEALTH_WAIT_S


def test_the_smoke_ceiling_is_not_the_conversion_criterion():
    """Looser on purpose. If they are ever made equal, the docstring above must change with them."""
    assert CONVERSION_CRITERION_HEALTH_WAIT_S == 0.2, "the handoff's criterion; not this file's to change"
    assert SMOKE_MAX_HEALTH_WAIT_S > CONVERSION_CRITERION_HEALTH_WAIT_S


# ---- the two that are fast: CI smoke ceiling, not the conversion criterion ---

def _best_fast_wait(app, url: str, **kw) -> float:
    """Smallest /health wait over three requests, after one warm-up. All must succeed."""
    worst_health_wait_during(app, "POST", url, **kw)
    waits = []
    for _ in range(3):
        r = worst_health_wait_during(app, "POST", url, **kw)
        assert r["slow_status"] == 200, f"{url} answered HTTP {r['slow_status']}"
        waits.append(r["health_s"])
    best = min(waits)
    log.info("ST1B smoke: %s /health wait %.3f s; conversion criterion (%.1f s) %s in this run",
             url, best, CONVERSION_CRITERION_HEALTH_WAIT_S,
             "met" if best <= CONVERSION_CRITERION_HEALTH_WAIT_S else "NOT met")
    return best


def test_manual_calibration_is_fast(app, jpg):
    points = dict(point1_x="10", point1_y="10", point2_x="400", point2_y="10", real_dimension="100")
    assert _best_fast_wait(app, "/api/blueprint/calibrate/manual", files=_image(jpg), data=points) <= SMOKE_MAX_HEALTH_WAIT_S


@pytest.mark.parametrize("method", ["paper", "scale", "body_heuristic"])
def test_calibration_is_fast(app, jpg, method):
    data = {"prefer_method": method, "known_scale_length": "25.5"}
    assert _best_fast_wait(app, "/api/blueprint/calibrate", files=_image(jpg), data=data) <= SMOKE_MAX_HEALTH_WAIT_S


# ---- the two that are disabled stubs ----------------------------------------

def test_vectorize_geometry_is_a_relocated_stub(app, jpg):
    r = worst_health_wait_during(app, "POST", "/api/blueprint/vectorize-geometry", files=_image(jpg))
    assert r["slow_status"] == 501 and r["health_s"] <= SMOKE_MAX_HEALTH_WAIT_S


def test_to_svg_answers_501_because_its_module_is_not_in_the_repo(app):
    from app.routers.blueprint import constants

    assert constants.VECTORIZER_AVAILABLE is False
    assert not (constants.BLUEPRINT_SERVICE_PATH / "vectorizer.py").exists()
    body = {"analysis_data": {"dimensions": [], "scale": "1:1"}, "format": "svg",
            "scale_correction": 1.0, "width_mm": 300, "height_mm": 200}
    r = worst_health_wait_during(app, "POST", "/api/blueprint/to-svg", json=body)
    assert r["slow_status"] == 501 and r["health_s"] <= SMOKE_MAX_HEALTH_WAIT_S


# ---- static cover for all six ------------------------------------------------

def test_all_six_are_in_the_async_handler_baseline():
    """Timing covers two; the ratchet baseline names all six, so none can be lost."""
    baseline = json.loads((API_ROOT / "app" / "ci" / "async_handlers_baseline.json").read_text(encoding="utf-8"))
    entries = set(baseline if isinstance(baseline, list) else baseline.get("handlers", baseline.get("violations", [])))
    assert [h for h in SIX_HANDLERS if h not in entries] == []


def test_fixtures_are_real_repo_files():
    assert BLUEPRINT_JPG.stat().st_size > 50_000 and BLUEPRINT_PDF.stat().st_size > 20_000
