"""ST-1 detector: an ``async def`` route handler that never yields is found, and the ratchet holds."""
from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

import pytest
from fastapi import APIRouter, FastAPI, UploadFile

from app.ci import check_async_handlers as chk

API_ROOT = Path(__file__).resolve().parents[2]
BASELINE = API_ROOT / "app" / "ci" / "async_handlers_baseline.json"

# The handlers findings S-01 and S-02 name. They stay in the baseline until fixed.
ST1_OPEN = {
    "app.routers.ai.assistant_router:chat",
    "app.routers.ai.assistant_router:get_history",
    "app.routers.ai.assistant_router:clear_history",
    "app.routers.ai.assistant_router:assistant_status",
    "app.routers.ai.defect_detection_router:analyze_defects",
    "app.routers.ai.defect_detection_router:defect_status",
    "app.routers.ai.wood_grading_router:analyze_wood_visual",
    "app.routers.ai.wood_grading_router:wood_grading_health",
    "app.routers.ai.recommendations_router:generate_recommendations",
    "app.routers.ai.recommendations_router:recommendations_status",
    "app.routers.simulation_consolidated_router:simulate_gcode_upload",
}


def _planted_app() -> FastAPI:
    app = FastAPI()
    nested = APIRouter(prefix="/nested")

    @nested.post("/blocking")
    async def planted_blocking():
        time.sleep(0.01)
        return {}

    @nested.post("/upload-only")
    async def planted_upload_only(file: UploadFile):
        data = await file.read()  # fetching input is not yielding for the work
        return {"n": len(data)}

    @nested.post("/yields")
    async def planted_yields():
        await asyncio.sleep(0)
        return {}

    @nested.post("/threaded")
    def planted_threaded():
        time.sleep(0.01)
        return {}

    app.include_router(nested, prefix="/api")
    return app


def _names(found: set[str]) -> set[str]:
    """Planted handler names only: FastAPI's own docs routes are async too and are not the subject."""
    return {k.rsplit(".", 1)[-1] for k in found} & {
        "planted_blocking", "planted_upload_only", "planted_yields", "planted_threaded",
    }


def test_planted_blocking_handlers_are_found_through_a_nested_router():
    found, examined = chk.survey(_planted_app())
    assert _names(found) == {"planted_blocking", "planted_upload_only"}
    assert examined >= 4


def test_zero_handlers_is_an_error():
    with pytest.raises(RuntimeError, match="0 handlers"):
        chk.survey(FastAPI(openapi_url=None, docs_url=None, redoc_url=None))


def test_compare_reports_new_and_stale():
    new, stale = chk.compare({"a:kept", "a:added"}, {"a:kept", "a:fixed"})
    assert (new, stale) == (["a:added"], ["a:fixed"])


@pytest.fixture(scope="module")
def real():
    from app.main import app

    return chk.survey(app)


def test_real_app_matches_the_committed_baseline(real):
    found, examined = real
    base = set(json.loads(BASELINE.read_text(encoding="utf-8")))
    new, stale = chk.compare(found, base)
    assert examined > 1000, f"only {examined} handlers examined"
    assert not new, f"new async handlers that never yield (make them def, or await real work): {new}"
    assert not stale, f"fixed or removed; delete from the baseline: {stale}"


def test_the_named_st1_handlers_are_detected(real):
    """S-01 and S-02 are open. The detector sees each one; none has been waved through."""
    found, _ = real
    assert ST1_OPEN <= found, sorted(ST1_OPEN - found)


def test_cli_fails_on_new_and_on_stale(tmp_path, capsys):
    base = json.loads(BASELINE.read_text(encoding="utf-8"))
    assert chk.main(["--baseline", str(BASELINE)]) == 0

    missing_one = tmp_path / "missing_one.json"
    missing_one.write_text(json.dumps(base[1:]))
    capsys.readouterr()
    assert chk.main(["--baseline", str(missing_one)]) == 2
    assert f"NEW    {base[0]}" in capsys.readouterr().out

    one_extra = tmp_path / "one_extra.json"
    one_extra.write_text(json.dumps(base + ["app.gone:fixed_handler"]))
    assert chk.main(["--baseline", str(one_extra)]) == 2
    assert "STALE  app.gone:fixed_handler" in capsys.readouterr().out
