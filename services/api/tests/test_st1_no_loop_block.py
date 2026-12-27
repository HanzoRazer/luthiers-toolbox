"""ST-1 witness: one slow request must not freeze the server for everyone.

Production runs one uvicorn process. A handler declared ``async def`` that
does its work without awaiting runs on the event loop, so ``/health`` (and
every other request) waits until it finishes. This file measures that on the
real app, with the upstream AI call replaced by a one-second stub.

S-01 (AI routes) and S-02 (G-code upload) are open: the five handlers below
block today. Each is marked ``xfail(strict=True, raises=LoopBlocked)``:

* it fails as expected only because ``/health`` waited, never for another
  reason (a broken stub or a changed route is a real failure);
* when a handler is fixed its test passes, strict xfail turns that into a
  failure, and the marker must be removed in the same change.

The controls show the probe passes on handlers that do not block.
"""
from __future__ import annotations

import base64
import json
import time
from types import SimpleNamespace

import pytest

from _loop_block_probe import worst_health_wait_during

UPSTREAM_S = 1.0          # stubbed model reply time
MAX_HEALTH_WAIT_S = 0.2   # /health must answer within this while the slow request runs
# CPU-bound parsing in a worker thread still competes for the interpreter lock:
# /health waited 0.19 to 0.46 s here. Parsing 800,000 lines on the event loop
# holds it for several seconds. A fixed limit between the two; a share of the
# request time is not stable, because reading the upload body yields and its
# length varies with load.
MAX_HEALTH_WAIT_CPU_S = 1.2
UPLOAD_LINES = 1_600_000  # hosted runner: 800k took 2.40 s against a 2.4 s floor; doubled
CONTROL_LINES = 120_000   # the JSON route simulates as well as parses, so it needs fewer


class LoopBlocked(AssertionError):
    """/health waited for the slow request: the handler ran on the event loop."""


class _SlowLLM:
    is_configured = True

    def __init__(self, content: str):
        self._content = content

    def request_text(self, **_kw):
        time.sleep(UPSTREAM_S)  # a synchronous upstream call, as httpx.Client makes
        return SimpleNamespace(content=self._content, total_tokens=1, model="stub")


class _SlowVision:
    is_configured = True

    def __init__(self, data: dict):
        self._data = data

    def analyze(self, **_kw):
        time.sleep(UPSTREAM_S)
        return SimpleNamespace(content=json.dumps(self._data), as_json=self._data)


RECOMMENDATIONS = json.dumps({
    "tonewoods": [{"name": "Sitka spruce", "reason": "stub", "score": 80}],
    "design": [{"feature": "bracing", "suggestion": "stub"}],
    "hardware": [{"item": "tuners", "recommendation": "stub"}],
    "reasoning": "stub",
})
DEFECTS = {
    "observations": "stub", "grain_spacing_estimate": "medium", "runout_visible": False,
    "anomalies_detected": False, "confidence": "low",
}
WOOD = {
    "observations": "stub", "grain_spacing_estimate": "medium", "grain_straightness": "straight",
    "figure_type": "plain", "color_uniformity": "uniform", "surface_anomalies": [], "confidence": "low",
}
IMAGE_B64 = base64.b64encode(b"\x89PNG" + b"\x00" * 400).decode()


@pytest.fixture(scope="module")
def app():
    from app.main import app as real_app

    return real_app


def _big_gcode(lines: int) -> str:
    return "G21\nG90\n" + "".join(f"G1 X{i % 500} Y{(i * 7) % 300} F1200\n" for i in range(lines))


def _stub_ai(monkeypatch):
    # The package re-exports each APIRouter under its module's name, so import the modules by path.
    import importlib

    assistant_router, defect_detection_router, recommendations_router, wood_grading_router = (
        importlib.import_module(f"app.routers.ai.{name}")
        for name in ("assistant_router", "defect_detection_router", "recommendations_router", "wood_grading_router")
    )
    monkeypatch.setattr(assistant_router, "get_llm_client", lambda *_a, **_k: _SlowLLM("stub reply"))
    monkeypatch.setattr(recommendations_router, "get_llm_client", lambda *_a, **_k: _SlowLLM(RECOMMENDATIONS))
    monkeypatch.setattr(defect_detection_router, "get_vision_client", lambda *_a, **_k: _SlowVision(DEFECTS))
    monkeypatch.setattr(wood_grading_router, "get_vision_client", lambda *_a, **_k: _SlowVision(WOOD))


def _measure_stubbed(app, url: str, body: dict) -> dict:
    """Run the request against the one-second stub and prove the stub was reached."""
    r = worst_health_wait_during(app, "POST", url, json=body)
    assert r["slow_status"] == 200, f"{url} did not reach the stub: {r}"
    assert r["slow_s"] >= UPSTREAM_S * 0.9, f"{url} returned before the stub finished: {r}"
    assert r["health_status"] == 200, r
    return r


def _require_not_blocked(r: dict, limit_s: float) -> None:
    if r["health_s"] >= limit_s:
        raise LoopBlocked(f"/health waited {r['health_s']:.2f} s (limit {limit_s:.2f} s) during a {r['slow_s']:.2f} s request")


AI_CASES = [
    pytest.param("/api/ai/assistant/chat", {"message": "hello", "session_id": "st1-witness"}, id="S-01 assistant chat"),
    pytest.param("/api/ai/recommendations/generate",
                 {"build_type": "acoustic", "target_tone": "warm", "playing_style": "fingerstyle", "budget": "mid"},
                 id="S-01 recommendations"),
    pytest.param("/api/ai/defects/analyze", {"image_base64": IMAGE_B64}, id="S-01 defect analysis"),
    pytest.param("/api/ai/wood-grading/analyze", {"image_base64": IMAGE_B64}, id="S-01 wood grading"),
]


@pytest.mark.xfail(strict=True, raises=LoopBlocked,
                   reason="S-01 open: async def handler calls the model synchronously (ledger row 36). Runtime fix is a separate PR")
@pytest.mark.parametrize("url, body", AI_CASES)
def test_ai_request_does_not_freeze_health(app, monkeypatch, url, body):
    _stub_ai(monkeypatch)
    _require_not_blocked(_measure_stubbed(app, url, body), MAX_HEALTH_WAIT_S)


def _measure_gcode(app, url: str, min_slow_s: float, **kw) -> dict:
    r = worst_health_wait_during(app, "POST", url, **kw)
    assert r["slow_status"] == 200, f"{url}: {r}"
    assert r["slow_s"] >= min_slow_s, f"{url} finished in {r['slow_s']:.2f} s: too little work to measure; raise the line count"
    assert r["health_status"] == 200, r
    return r


@pytest.mark.xfail(strict=True, raises=LoopBlocked,
                   reason="S-02 open: /api/cam/sim/upload parses inside async def (ledger row 37). Runtime fix is a separate PR")
def test_gcode_upload_does_not_freeze_health(app):
    r = _measure_gcode(app, "/api/cam/sim/upload", 1.5 * MAX_HEALTH_WAIT_CPU_S, files={"file": ("big.nc", _big_gcode(UPLOAD_LINES).encode(), "text/plain")})
    _require_not_blocked(r, MAX_HEALTH_WAIT_CPU_S)


def test_control_plain_def_gcode_route_does_not_freeze_health(app):
    """Same module, same kind of parsing work, but a plain ``def`` handler: FastAPI runs it in a thread."""
    r = _measure_gcode(app, "/api/cam/sim/gcode", 0.5, json={"gcode": _big_gcode(CONTROL_LINES)})
    _require_not_blocked(r, MAX_HEALTH_WAIT_CPU_S)


def test_control_fast_request_does_not_freeze_health(app):
    r = worst_health_wait_during(app, "GET", "/api/health/detailed")
    assert r["slow_status"] == 200 and r["health_status"] == 200, r
    _require_not_blocked(r, MAX_HEALTH_WAIT_S)
