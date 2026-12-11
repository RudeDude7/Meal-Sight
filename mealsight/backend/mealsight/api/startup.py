"""Background initialization of the MCP servers, so the API binds its port at once.

WHY. The three MCP servers are subprocesses, and on a host that gives the service a small CPU share
they take minutes to come up (importing one measured 58 s at 0.1 CPU, 1.6 s at a full CPU). When the
lifespan awaited them, uvicorn opened its port only afterwards, so a platform that waits for an open
port could time the deploy out before the app ever answered. Now the lifespan returns immediately and
this task starts the servers while the app is already serving:

  * /livez answers as soon as the process is up;
  * /health reports state "starting" (HTTP 200, so a health check does not restart a warming-up container),
    then "healthy", or "failed" (HTTP 503) if the servers never come up;
  * a request that needs the servers before they are ready gets a clear 503 "service_starting" with
    Retry-After, never a hang or a stack trace (mealsight.api.dependencies.get_mcp_manager).

A failed attempt is retried (the usual cause on a slow host is a timeout), and every failure is logged at
ERROR and held in `last_error`, so a server that never comes up is visible in /health rather than silent.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from fastapi import FastAPI

from mealsight.agent.mcp_client import EXPECTED_TOOLS, MCPClientManager
from mealsight.utils.logging import get_logger

logger = get_logger("mealsight.api.startup")

StartupState = Literal["starting", "ready", "failed"]

DEFAULT_ATTEMPTS = 3
DEFAULT_RETRY_DELAY_SECONDS = 20.0


@dataclass
class McpStartup:
    state: StartupState = "starting"
    attempt: int = 0
    max_attempts: int = DEFAULT_ATTEMPTS
    last_error: str | None = None
    started_at: float = field(default_factory=time.monotonic)
    ready_after_seconds: float | None = None

    @property
    def elapsed_seconds(self) -> float:
        return round(time.monotonic() - self.started_at, 1)

    def snapshot(self) -> dict[str, Any]:
        elapsed = self.ready_after_seconds if self.ready_after_seconds is not None else self.elapsed_seconds
        return {
            "state": self.state,
            "elapsed_seconds": elapsed,
            "attempt": self.attempt,
            "max_attempts": self.max_attempts,
            **({"last_error": self.last_error} if self.last_error else {}),
        }

    def server_statuses(self) -> dict[str, Any]:
        """Per-server status while the servers are not (all) up. The manager starts them as one unit, so they
        share the state; the failure text names the server(s) that did not come up."""
        status = "failed" if self.state == "failed" else "starting"
        return {
            name: {"status": status, **({"detail": self.last_error} if self.last_error else {})}
            for name in EXPECTED_TOOLS
        }


async def start_mcp_in_background(
    app: FastAPI,
    startup: McpStartup,
    make_manager: Callable[[], MCPClientManager],
    *,
    retry_delay_seconds: float = DEFAULT_RETRY_DELAY_SECONDS,
) -> None:
    """Starts a manager, retrying a failed attempt. On success the manager is published on app.state and the
    state flips to "ready"; after the last failed attempt it flips to "failed" (the process keeps serving)."""
    while startup.attempt < startup.max_attempts:
        startup.attempt += 1
        manager = make_manager()
        try:
            await manager.start()
        except asyncio.CancelledError:
            await manager.shutdown()
            raise
        except Exception as exc:
            startup.last_error = f"{type(exc).__name__}: {exc}"
            logger.error(
                "mcp_startup_attempt_failed",
                attempt=startup.attempt,
                max_attempts=startup.max_attempts,
                error=startup.last_error,
            )
            await manager.shutdown()
            if startup.attempt < startup.max_attempts:
                await asyncio.sleep(retry_delay_seconds)
            continue
        app.state.mcp_manager = manager
        startup.ready_after_seconds = startup.elapsed_seconds
        startup.last_error = None
        startup.state = "ready"
        logger.info("mcp_startup_ready", attempt=startup.attempt, seconds=startup.ready_after_seconds)
        return
    startup.state = "failed"
    logger.error("mcp_startup_failed", attempts=startup.attempt, error=startup.last_error)
