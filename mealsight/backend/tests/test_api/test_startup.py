"""The port opens first and the MCP servers start in the background: what each endpoint says meanwhile."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from mealsight.agent.mcp_client import EXPECTED_TOOLS, MCPServerStartupError
from mealsight.api.app import create_app
from mealsight.api.health import reset_provider_cache
from mealsight.api.idempotency import IdempotencyStore
from mealsight.api.rate_limit import SubmissionRateLimiter
from mealsight.api.sessions import SessionStore
from mealsight.api.startup import McpStartup, start_mcp_in_background
from tests.test_api.test_app import FakeHealthHttpClient, FakeManager, _search_recipes_ok


@pytest.fixture(autouse=True)
def _reset_health_cache() -> None:
    # /health caches provider reachability at module level; another test's result must not leak into these.
    reset_provider_cache()


class GatedManager(FakeManager):
    """A manager whose start() blocks until the test lets it, or raises."""

    def __init__(self, gate: asyncio.Event, fail: bool = False) -> None:
        super().__init__(responses={("recipe_engine", "search_recipes"): _search_recipes_ok()})
        self.gate, self.fail, self.shut_down = gate, fail, False

    async def start(self) -> None:
        await self.gate.wait()
        if self.fail:
            raise MCPServerStartupError("recipe_engine: Timed out while waiting for response")

    async def shutdown(self) -> None:
        self.shut_down = True


@asynccontextmanager
async def starting_app(
    managers: list[GatedManager], attempts: int = 1
) -> AsyncIterator[tuple[httpx.AsyncClient, McpStartup]]:
    """The real startup wiring (state, background task, dependency gate, health route) with fake managers."""
    startup = McpStartup(max_attempts=attempts)
    made = iter(managers)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.mcp_manager = None
        app.state.mcp_startup = startup
        app.state.sessions = SessionStore()
        app.state.rate_limiter = SubmissionRateLimiter(limit=100)
        app.state.health_http_client = FakeHealthHttpClient()
        app.state.idempotency_store = IdempotencyStore()
        task = asyncio.create_task(
            start_mcp_in_background(app, startup, lambda: next(made), retry_delay_seconds=0.01)  # type: ignore[arg-type]
        )
        yield
        task.cancel()

    app = create_app(lifespan_override=lifespan)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        yield client, startup


async def test_livez_and_health_answer_while_the_servers_are_still_starting() -> None:
    gate = asyncio.Event()
    async with starting_app([GatedManager(gate)]) as (client, _startup):
        assert (await client.get("/livez")).json() == {"status": "alive"}
        response = await client.get("/health")
        body = response.json()
        assert response.status_code == 200, "starting must not look unhealthy to a platform health check"
        assert body["status"] == "starting"
        assert body["startup"]["state"] == "starting"
        assert {s["status"] for s in body["mcp_servers"].values()} == {"starting"}
        assert set(body["mcp_servers"]) == set(EXPECTED_TOOLS)
        gate.set()


async def test_a_request_that_needs_the_servers_gets_an_honest_503_with_retry_after() -> None:
    gate = asyncio.Event()
    async with starting_app([GatedManager(gate)]) as (client, _startup):
        response = await client.post("/api/recommend", data={"text": "dinner"})
        assert response.status_code == 503
        assert response.headers["retry-after"] == "10"
        body = response.json()
        assert body["code"] == "service_starting"
        assert "Nothing is wrong" in body["message"]
        gate.set()


async def test_once_the_servers_are_up_health_is_healthy_and_requests_flow() -> None:
    gate = asyncio.Event()
    async with starting_app([GatedManager(gate)]) as (client, startup):
        gate.set()
        for _ in range(500):
            if startup.state == "ready":
                break
            await asyncio.sleep(0.01)
        body = (await client.get("/health")).json()
        assert startup.state == "ready"
        assert body["status"] == "healthy"
        assert body["startup"]["state"] == "ready"
        assert (await client.post("/api/recommend", data={})).status_code != 503


async def test_a_failed_start_is_retried_and_then_visible_in_health_not_silent() -> None:
    gate = asyncio.Event()
    gate.set()
    managers = [GatedManager(gate, fail=True), GatedManager(gate, fail=True)]
    async with starting_app(managers, attempts=2) as (client, startup):
        for _ in range(500):
            if startup.state == "failed":
                break
            await asyncio.sleep(0.01)
        response = await client.get("/health")
        body = response.json()
        assert response.status_code == 503
        assert body["status"] == "failed"
        assert body["startup"]["attempt"] == 2 and body["startup"]["max_attempts"] == 2
        assert "Timed out" in body["startup"]["last_error"]
        assert all(m.shut_down for m in managers), "a failed attempt must not leave subprocesses behind"
        refused = await client.post("/api/recommend", data={"text": "dinner"})
        assert refused.status_code == 503 and refused.json()["code"] == "service_failed"


async def test_a_retry_that_succeeds_ends_ready_with_the_error_cleared() -> None:
    gate = asyncio.Event()
    gate.set()
    ok: Any = GatedManager(gate)
    async with starting_app([GatedManager(gate, fail=True), ok], attempts=3) as (_client, startup):
        for _ in range(500):
            if startup.state == "ready":
                break
            await asyncio.sleep(0.01)
        assert startup.state == "ready" and startup.attempt == 2 and startup.last_error is None


async def test_the_real_lifespan_brings_stored_grocery_lists_up_to_date_before_the_servers_start(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A list saved by an older version is rewritten at startup, so the page never reads the old form."""
    from mealsight.api import app as app_module

    order: list[str] = []

    async def migrate() -> int:
        order.append("migrate")
        return 0

    async def start_mcp(*_args: Any, **_kwargs: Any) -> None:
        order.append("mcp")

    monkeypatch.setattr("mealsight.pantry.grocery_migrate.migrate_stored_lists", migrate)
    monkeypatch.setattr(app_module, "start_mcp_in_background", start_mcp)

    app = app_module.create_app()
    async with app.router.lifespan_context(app):
        await asyncio.sleep(0.05)

    assert order == ["migrate", "mcp"]
