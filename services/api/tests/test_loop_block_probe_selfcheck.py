"""The probe must be able to fail: a planted blocking handler is caught, a planted non-blocking one is not."""
import asyncio
import time

from fastapi import FastAPI

from _loop_block_probe import health_wait_during, worst_health_wait_during


def _app():
    app = FastAPI()

    @app.get("/health")
    def health():
        return {"ok": True}

    @app.post("/blocking")
    async def blocking():
        time.sleep(1.0)  # sync work inside async def: blocks the loop
        return {}

    @app.post("/late")
    async def late():
        await asyncio.sleep(0.3)  # yields first, as reading an upload body does
        time.sleep(1.0)  # then blocks the loop
        return {}

    @app.post("/threaded")
    def threaded():
        time.sleep(1.0)  # plain def: FastAPI runs it in a worker thread
        return {}

    return app


def test_blocking_handler_is_caught():
    r = health_wait_during(_app(), "POST", "/blocking")
    assert r["health_s"] > 0.8, r


def test_threaded_handler_passes():
    r = health_wait_during(_app(), "POST", "/threaded")
    assert r["health_s"] < 0.2, r


def test_single_sample_misses_a_handler_that_blocks_late():
    """Why the sampling probe exists: one early sample lands before the blocking work starts."""
    r = health_wait_during(_app(), "POST", "/late")
    assert r["health_s"] < 0.2, r


def test_sampling_probe_catches_a_handler_that_blocks_late():
    r = worst_health_wait_during(_app(), "POST", "/late")
    assert r["health_s"] > 0.8, r


def test_sampling_probe_catches_blocking_handler():
    r = worst_health_wait_during(_app(), "POST", "/blocking")
    assert r["health_s"] > 0.8, r


def test_sampling_probe_passes_threaded_handler():
    r = worst_health_wait_during(_app(), "POST", "/threaded")
    assert r["health_s"] < 0.2 and r["samples"] > 5, r
