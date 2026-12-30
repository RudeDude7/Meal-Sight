"""Health-check logic for GET /health: three independent checks —
each MCP server (reachable, and reporting its expected tool count),
each LLM provider (a cheap, real reachability probe against its own
models-list endpoint — no completion, no token cost), and the recipe
database (population, checked through recipe_engine's own
search_recipes rather than any direct DB access, matching this whole
API's "no direct database access from the API layer" rule).

Provider reachability is cached briefly (HEALTH_CACHE_SECONDS) rather
than probed on every single /health hit: a load balancer or uptime
monitor polling this endpoint every few seconds would otherwise turn
into a steady drip of real outbound calls to Mistral/Groq for no real
benefit — reachability doesn't change that fast, and the cache is
per-provider, so one being briefly slow to answer doesn't block
reporting on the other three checks.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

import httpx

from mealsight.agent.mcp_client import EXPECTED_TOOLS, MCPClientManager
from mealsight.api.sessions import SessionStore
from mealsight.api.startup import McpStartup
from mealsight.config.settings import settings
from mealsight.providers import credentials
from mealsight.providers.groq import BASE_URL as GROQ_BASE_URL
from mealsight.providers.mistral import BASE_URL as MISTRAL_BASE_URL
from mealsight.utils.logging import get_logger

logger = get_logger("mealsight.api.health")

HEALTH_CACHE_SECONDS = 30.0
PROBE_TIMEOUT_SECONDS = 3.0

_provider_cache: dict[str, tuple[float, dict[str, Any]]] = {}


def reset_provider_cache() -> None:
    """Test-only: clears the reachability cache so a test can force a
    fresh probe instead of reusing another test's cached result."""
    _provider_cache.clear()


async def _check_mcp_servers(manager: MCPClientManager) -> dict[str, Any]:
    """Each server is probed on its own, so a dead one is reported dead and the live ones are reported live
    (a single failing call used to mark all three down)."""
    names = list(EXPECTED_TOOLS)
    probes = await asyncio.gather(*(manager.probe(name, PROBE_TIMEOUT_SECONDS) for name in names))
    return dict(zip(names, probes, strict=True))


def _credentials_status(status_code: int) -> dict[str, Any]:
    """What the provider's own models-list endpoint (an authenticated, free call) says about the key."""
    if status_code == 401:
        return {"status": "down", "detail": "API key rejected (HTTP 401)"}
    if status_code == 403:
        return {
            "status": "down",
            "detail": "forbidden (HTTP 403): the key lacks access or the request was blocked",
        }
    return {"status": "up" if status_code < 500 else "down"}


async def _probe_provider(
    client: httpx.AsyncClient, name: str, url: str, headers: dict[str, str]
) -> dict[str, Any]:
    if credentials.is_rejected(name):
        # A real call was just refused with a 401: that is more recent than any cached "up".
        return {"status": "down", "detail": "API key rejected (HTTP 401 on a real request)"}
    if headers.get("Authorization", "").strip() in ("Bearer", "Bearer "):
        return {"status": "down", "detail": "no API key is configured"}
    cached = _provider_cache.get(name)
    if cached is not None and (time.monotonic() - cached[0]) < HEALTH_CACHE_SECONDS:
        return cached[1]

    try:
        response = await client.get(url, headers=headers, timeout=PROBE_TIMEOUT_SECONDS)
        status_result = _credentials_status(response.status_code)
    except Exception as exc:
        status_result = {"status": "down", "detail": str(exc)}

    _provider_cache[name] = (time.monotonic(), status_result)
    return status_result


async def _check_providers(client: httpx.AsyncClient) -> dict[str, Any]:
    mistral_result, groq_result = await asyncio.gather(
        _probe_provider(
            client,
            "mistral",
            f"{MISTRAL_BASE_URL}/models",
            {"Authorization": f"Bearer {settings.mistral_api_key.get_secret_value()}"},
        ),
        _probe_provider(
            client,
            "groq",
            f"{GROQ_BASE_URL}/models",
            {"Authorization": f"Bearer {settings.groq_api_key.get_secret_value()}"},
        ),
    )
    return {"mistral": mistral_result, "groq": groq_result}


async def _check_recipe_database(manager: MCPClientManager, recipe_service: dict[str, Any]) -> dict[str, Any]:
    if recipe_service["status"] != "up":
        # Do not call it: a call would respawn a dead server, and a health report must describe, not repair.
        return {"status": "down", "detail": f"recipe service {recipe_service.get('detail', 'down')}"}
    result = await manager.call_tool("recipe_engine", "search_recipes", {"max_results": 1})
    if not result.success or not isinstance(result.data, dict):
        return {"status": "down", "detail": result.error or "search_recipes call failed"}

    total = result.data.get("total_matched", 0)
    return {"status": "up" if total > 0 else "down", "recipe_count": total}


def build_startup_report(startup: McpStartup, sessions: SessionStore | None = None) -> dict[str, Any]:
    """The /health body while the MCP servers are not (all) up. It carries the same keys as the full report so
    a client that reads it needs no special case, with status "starting" or "failed" and the startup detail.
    Nothing is probed: on a slow host that would be slow, and there is nothing to ask yet."""
    return {
        "status": startup.state,
        "startup": startup.snapshot(),
        "mcp_servers": startup.server_statuses(),
        "providers": {"mistral": {"status": "unknown"}, "groq": {"status": "unknown"}},
        "recipe_database": {"status": startup.state},
        "demo": _demo_capacity(sessions),
    }


def _demo_capacity(sessions: SessionStore | None) -> dict[str, Any]:
    """What a visitor should know before waiting: how many runs are ahead of them, and how often the
    provider lets a request start. Derived from the live limiter spec, not a hard-coded number, so it
    stays true if the provider's limits change again."""
    spec = settings.get_rate_limit(settings.REASONING_MODEL)
    return {
        "active_runs": sessions.active_count() if sessions is not None else 0,
        "seconds_between_requests": round(1 / spec.rps, 1) if spec.rps > 0 else None,
        # What the provider accepts in a minute, taken at once: a lone request is quick, the next waits.
        "requests_per_minute": spec.window_requests if spec.window_requests else round(spec.rps * 60),
    }


async def build_health_report(
    manager: MCPClientManager, http_client: httpx.AsyncClient, sessions: SessionStore | None = None
) -> dict[str, Any]:
    mcp_servers, providers = await asyncio.gather(_check_mcp_servers(manager), _check_providers(http_client))
    recipe_database = await _check_recipe_database(manager, mcp_servers["recipe_engine"])

    all_ok = (
        all(server["status"] == "up" for server in mcp_servers.values())
        and all(provider["status"] == "up" for provider in providers.values())
        and recipe_database["status"] == "up"
    )

    return {
        "status": "healthy" if all_ok else "degraded",
        "mcp_servers": mcp_servers,
        "providers": providers,
        "recipe_database": recipe_database,
        "demo": _demo_capacity(sessions),
    }
