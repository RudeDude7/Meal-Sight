"""GET /health — reports API status, each MCP server (up/down plus its
tool count), each LLM provider's real reachability, and recipe database
population. Returns 503 with the same body when anything is down, so a
caller doesn't have to parse a 200 response body to find out something
is actually broken.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request, Response

from mealsight.api.dependencies import HealthHttpClientDep, SessionsDep
from mealsight.api.health import build_health_report, build_startup_report
from mealsight.api.startup import McpStartup

router = APIRouter(tags=["health"])


@router.get("/livez")
async def livez() -> dict[str, str]:
    """Liveness only: the process is up and serving, nothing else, on purpose. /health probes the model
    providers and returns 503 when one is down: right for a visitor-facing status, wrong for a host's restart
    check (a provider blip would make the host restart a healthy service). Render's healthCheckPath points
    here."""
    return {"status": "alive"}


@router.get("/health")
async def health(
    request: Request,
    response: Response,
    http_client: HealthHttpClientDep,
    sessions: SessionsDep,
) -> dict[str, Any]:
    """Three distinct answers. "healthy" (200): every server is up and the providers are reachable. "starting"
    (200, deliberately): the process is up and the MCP servers are still being brought up in the
    background, so a platform health check does not restart a container that is merely warming up.
    "failed" (503): the servers did not come up after every attempt. "degraded" (503): started, but
    something is down."""
    startup: McpStartup | None = getattr(request.app.state, "mcp_startup", None)
    if startup is not None and startup.state != "ready":
        if startup.state == "failed":
            response.status_code = 503
        return build_startup_report(startup, sessions)
    report = await build_health_report(request.app.state.mcp_manager, http_client, sessions)
    if startup is not None:
        report["startup"] = startup.snapshot()
    if report["status"] != "healthy":
        response.status_code = 503
    return report
