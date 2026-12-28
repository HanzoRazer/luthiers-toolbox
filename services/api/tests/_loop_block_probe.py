"""Measure whether a request blocks the server's event loop (ST-1).

Runs a slow request and /health concurrently in one event loop through
httpx's ASGI transport, the same way uvicorn serves them. If the slow
handler blocks the loop, /health cannot answer until it finishes.
Test-only. Never import this from app/.
"""
from __future__ import annotations

import asyncio
import time
from typing import Any, Dict, Tuple

import httpx


async def _timed(client: httpx.AsyncClient, method: str, url: str, **kw: Any) -> Tuple[float, int]:
    t0 = time.perf_counter()
    r = await client.request(method, url, **kw)
    return time.perf_counter() - t0, r.status_code


async def _probe(app: Any, method: str, url: str, kw: Dict[str, Any], lead_s: float) -> Dict[str, float]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://probe") as client:
        await client.get("/health")  # warm-up, outside the measurement
        slow = asyncio.create_task(_timed(client, method, url, **kw))
        due = time.perf_counter() + lead_s  # when /health is sent
        await asyncio.sleep(lead_s)  # let the slow handler start
        r = await client.get("/health")
        # Measured from when /health was due, not from when the loop let it run:
        # a blocked loop delays the start of this coroutine too.
        health_s, health_status = time.perf_counter() - due, r.status_code
        slow_s, slow_status = await slow
    return {"health_s": health_s, "health_status": health_status, "slow_s": slow_s, "slow_status": slow_status}


def health_wait_during(app: Any, method: str, url: str, lead_s: float = 0.05, **kw: Any) -> Dict[str, float]:
    """Seconds /health waited while ``method url`` was in progress."""
    return asyncio.run(_probe(app, method, url, kw, lead_s))


async def _probe_worst(app: Any, method: str, url: str, kw: Dict[str, Any], interval_s: float) -> Dict[str, float]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://probe") as client:
        await client.get("/health")  # warm-up, outside the measurement
        slow = asyncio.create_task(_timed(client, method, url, **kw))
        worst, samples, status = 0.0, 0, 200
        while not slow.done():
            due = time.perf_counter() + interval_s
            await asyncio.sleep(interval_s)
            r = await client.get("/health")
            worst = max(worst, time.perf_counter() - due)  # from when it was due, as above
            samples += 1
            if r.status_code != 200:
                status = r.status_code
        slow_s, slow_status = await slow
    return {"health_s": worst, "health_status": status, "slow_s": slow_s, "slow_status": slow_status, "samples": samples}


def worst_health_wait_during(app: Any, method: str, url: str, interval_s: float = 0.02, **kw: Any) -> Dict[str, float]:
    """Longest /health wait over the whole life of ``method url``, sampled every ``interval_s``.

    ``health_wait_during`` takes one sample ``lead_s`` after the request starts.
    That misses a handler whose blocking work begins later, for example after a
    large upload body has been read. This samples until the request finishes.
    """
    return asyncio.run(_probe_worst(app, method, url, kw, interval_s))
