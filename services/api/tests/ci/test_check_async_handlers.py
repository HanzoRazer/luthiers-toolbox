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


# --- Reachability: an await the handler can never run does not clear it. ---------------
# Run through main(), the entry point the CI step calls, with the planted app in place
# of the real one.

def _reachability_app() -> FastAPI:
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)

    @app.post("/dead-nested")
    async def dead_nested_async():
        async def never_called():
            await asyncio.sleep(0)

        time.sleep(0.01)
        return {}

    @app.post("/dead-if-false")
    async def dead_if_false():
        if False:
            await asyncio.sleep(0)
        time.sleep(0.01)
        return {}

    @app.post("/dead-after-return")
    async def dead_after_return():
        time.sleep(0.01)
        return {}
        await asyncio.sleep(0)

    @app.post("/dead-after-raise")
    async def dead_after_raise():
        time.sleep(0.01)
        raise RuntimeError("planted")
        await asyncio.sleep(0)

    @app.post("/no-await")
    async def control_no_await():
        time.sleep(0.01)
        return {}

    @app.post("/live-direct")
    async def control_live_direct():
        await asyncio.sleep(0)
        return {}

    @app.post("/live-branch")
    async def control_live_branch(flag: bool = False):
        if flag:
            await asyncio.sleep(0)
        return {}

    @app.post("/live-before-return")
    async def control_live_before_return(flag: bool = False):
        if flag:
            return {}
        await asyncio.sleep(0)
        return {}

    return app


DEAD_AWAIT = {"dead_nested_async", "dead_if_false", "dead_after_return", "dead_after_raise"}
LIVE_AWAIT = {"control_live_direct", "control_live_branch", "control_live_before_return"}


def _flagged_by_cli(monkeypatch, capsys, tmp_path) -> set[str]:
    import app.main

    monkeypatch.setattr(app.main, "app", _reachability_app())
    empty = tmp_path / "empty_baseline.json"
    empty.write_text("[]")
    capsys.readouterr()
    code = chk.main(["--baseline", str(empty)])
    out = capsys.readouterr().out
    assert code == 2, out
    assert "route handlers examined: 8" in out, out
    return {line.split()[1].rsplit(".", 1)[-1] for line in out.splitlines() if line.startswith("NEW ")}


@pytest.mark.parametrize("name", sorted(DEAD_AWAIT))
def test_an_unreachable_await_does_not_clear_a_handler(monkeypatch, capsys, tmp_path, name):
    assert name in _flagged_by_cli(monkeypatch, capsys, tmp_path)


def test_reachability_controls(monkeypatch, capsys, tmp_path):
    flagged = _flagged_by_cli(monkeypatch, capsys, tmp_path)
    assert "control_no_await" in flagged, "a handler with no await must still be flagged"
    assert not (LIVE_AWAIT & flagged), "a reachable await, direct or in a live branch, must clear the handler"
    assert flagged == DEAD_AWAIT | {"control_no_await"}


# --- The bounded rules, one function each. Expected value = reachable real awaits. -----

async def _dead_else_of_if_true():
    if True:
        return 1
    else:
        await asyncio.sleep(0)


async def _dead_while_zero():
    while 0:
        await asyncio.sleep(0)


async def _dead_after_both_branches_exit(flag):
    if flag:
        return 1
    else:
        raise ValueError(flag)
    await asyncio.sleep(0)


async def _dead_after_break(items):
    for item in items:
        break
        await asyncio.sleep(0)


async def _dead_arm_of_conditional_expression():
    return 1 if True else await asyncio.sleep(0)


async def _dead_after_short_circuit():
    return False and await asyncio.sleep(0)


async def _dead_in_lambda_default_scope():
    make = lambda: asyncio.sleep(0)  # noqa: E731  (no await can live in a lambda; the call is not followed)
    return make


async def _dead_after_try_that_always_exits():
    try:
        return 1
    except ValueError:
        raise
    await asyncio.sleep(0)


async def _live_in_finally():
    try:
        return 1
    finally:
        await asyncio.sleep(0)


async def _live_after_try_whose_handler_falls_through():
    try:
        return 1
    except ValueError:
        pass
    await asyncio.sleep(0)


async def _live_after_with_that_raises(cm):
    with cm:
        raise ValueError("a context manager may swallow this")
    await asyncio.sleep(0)


async def _live_in_loop_and_else(items):
    for item in items:
        await asyncio.sleep(0)
    else:
        await asyncio.sleep(0)


async def _live_async_with(lock):
    async with lock:
        return 1


async def _live_in_return_value():
    return await asyncio.sleep(0)


async def _live_unknown_condition_is_not_evaluated(flag):
    if flag and False:
        await asyncio.sleep(0)


@pytest.mark.parametrize("fn, expected", [
    (_dead_else_of_if_true, 0),
    (_dead_while_zero, 0),
    (_dead_after_both_branches_exit, 0),
    (_dead_after_break, 0),
    (_dead_arm_of_conditional_expression, 0),
    (_dead_after_short_circuit, 0),
    (_dead_in_lambda_default_scope, 0),
    (_dead_after_try_that_always_exits, 0),
    (_live_in_finally, 1),
    (_live_after_try_whose_handler_falls_through, 1),
    (_live_after_with_that_raises, 1),
    (_live_in_loop_and_else, 2),
    (_live_async_with, 1),
    (_live_in_return_value, 1),
    (_live_unknown_condition_is_not_evaluated, 1),
], ids=lambda v: v.__name__.lstrip("_") if callable(v) else None)
def test_reachable_await_rules(fn, expected):
    assert chk._real_awaits(fn) == expected
