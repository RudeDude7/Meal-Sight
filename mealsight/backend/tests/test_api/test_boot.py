"""The front door that opens the port before the heavy application import finishes."""

from __future__ import annotations

import asyncio
import json
import threading
from typing import Any

from mealsight.api.boot import ASGIApp, Boot, Receive, Scope, Send


async def _http(app: ASGIApp, path: str, method: str = "GET") -> tuple[int, dict[str, str], Any]:
    sent: list[dict[str, Any]] = []

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    await app({"type": "http", "path": path, "method": method, "headers": []}, receive, send)
    start = next(m for m in sent if m["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    headers = {k.decode(): v.decode() for k, v in start["headers"]}
    return start["status"], headers, (json.loads(body) if body else None)


class _Lifespan:
    """Drives the ASGI lifespan protocol by hand."""

    def __init__(self, app: ASGIApp) -> None:
        self.inbox: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self.outbox: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self.task = asyncio.create_task(app({"type": "lifespan"}, self.inbox.get, self.outbox.put))

    async def startup(self) -> None:
        await self.inbox.put({"type": "lifespan.startup"})
        assert (await asyncio.wait_for(self.outbox.get(), 2))["type"] == "lifespan.startup.complete"

    async def shutdown(self) -> None:
        await self.inbox.put({"type": "lifespan.shutdown"})
        assert (await asyncio.wait_for(self.outbox.get(), 2))["type"] == "lifespan.shutdown.complete"
        await self.task


class _RealApp:
    """Stands in for mealsight.api.app.app: an ASGI app with a lifespan context, like FastAPI's."""

    def __init__(self) -> None:
        self.entered = self.exited = False
        self.router = self

    def lifespan_context(self, _app: object) -> _RealApp:
        return self

    async def __aenter__(self) -> None:
        self.entered = True

    async def __aexit__(self, *exc: object) -> None:
        self.exited = True

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b'{"from": "real app"}'})


async def test_the_port_opens_before_the_heavy_import_finishes_and_says_so_honestly() -> None:
    release = threading.Event()
    real = _RealApp()

    def slow_import() -> ASGIApp:
        release.wait(5)  # the real import, blocked on a thread
        return real

    boot = Boot(load=slow_import)
    lifespan = _Lifespan(boot)
    await lifespan.startup()  # returns at once: uvicorn can bind now

    status, headers, body = await _http(boot, "/livez")
    assert (status, body) == (200, {"status": "alive"}) and headers["access-control-allow-origin"] == "*"

    status, _, body = await _http(boot, "/health")
    assert status == 200, "still loading must not look unhealthy to a platform health check"
    assert body["status"] == "starting" and body["startup"]["phase"] == "loading_application"
    assert "mcp_servers" in body, "same shape as the full report, so a client needs no special case"

    status, headers, body = await _http(boot, "/api/recommend", "POST")
    assert status == 503 and headers["retry-after"] == "10"
    assert body["code"] == "service_starting" and "Nothing is wrong" in body["message"]

    release.set()
    for _ in range(200):
        if boot._real is not None:
            break
        await asyncio.sleep(0.01)
    assert real.entered, "the real application's own lifespan (which starts the MCP servers) must run"
    status, _, body = await _http(boot, "/api/anything")
    assert (status, body) == (200, {"from": "real app"})

    await lifespan.shutdown()
    assert real.exited


async def test_a_websocket_during_loading_is_told_to_try_again_later() -> None:
    boot = Boot(load=lambda: _RealApp())
    sent: list[dict[str, Any]] = []

    async def receive() -> dict[str, Any]:
        return {"type": "websocket.connect"}

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    await boot({"type": "websocket", "path": "/ws/x"}, receive, send)
    assert sent == [{"type": "websocket.close", "code": 1013}]


async def test_an_import_failure_is_visible_in_health_and_does_not_crash_the_process() -> None:
    def broken() -> ASGIApp:
        raise RuntimeError("Missing required environment variable(s): MISTRAL_API_KEY")

    boot = Boot(load=broken)
    lifespan = _Lifespan(boot)
    await lifespan.startup()
    for _ in range(200):
        if boot._error:
            break
        await asyncio.sleep(0.01)

    assert (await _http(boot, "/livez"))[0] == 200, "the process is alive; it just cannot serve the app"
    status, _, body = await _http(boot, "/health")
    assert status == 503 and body["status"] == "failed"
    assert "MISTRAL_API_KEY" in body["startup"]["last_error"]
    status, _, body = await _http(boot, "/api/recommend", "POST")
    assert status == 503 and body["code"] == "service_failed"
    assert body["message"] == "MealSight could not load. It needs a restart."  # the cause stays on /health
    await lifespan.shutdown()


async def test_a_cors_preflight_during_loading_is_answered() -> None:
    boot = Boot(load=lambda: _RealApp())
    status, headers, _ = await _http(boot, "/api/recommend", "OPTIONS")
    assert status == 204 and headers["access-control-allow-origin"] == "*"
