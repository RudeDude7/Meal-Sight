"""A tiny ASGI front door that opens the port at once and loads the real application behind it.

WHY. Starting the MCP servers in the background (mealsight.api.startup) was not enough on a host with a
very small
CPU share: before uvicorn can open its port it must IMPORT the application module (FastAPI, the MCP client,
LangGraph, Pillow, ...), which measured about a minute at 0.1 CPU. A platform that waits for an open port
can time
out in that gap. This module imports nothing heavy (standard library only), so uvicorn binds within
seconds; the
real application is imported on a background thread and takes over when it is ready.

While the real application is loading:
  * GET /livez      200 {"status": "alive"}     (the process is up)
  * GET /health     200 {"status": "starting"}   (or 503 {"status": "failed"} if the import itself failed)
  * any other HTTP  503 {"code": "service_starting", ...} with Retry-After, in the API's normal error shape
  * WebSocket       closed with 1013 ("try again later")
After it is loaded every request goes to the real application unchanged, and the real application then
starts the
MCP servers in the background and reports its own "starting" / "healthy" / "failed" (mealsight.api.startup).

An import failure (a missing key, a broken install) is kept and shown in /health instead of crashing the
process.
CORS: these early responses carry `access-control-allow-origin: *`; they hold only public status text, and
without
it a browser on another origin could not read the explanation.

Run it with `uvicorn mealsight.api.boot:app` (the Dockerfile does). `uvicorn mealsight.api.app:app` still
works and
simply skips this stage.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import time
from collections.abc import Awaitable, Callable, MutableMapping
from typing import Any

Scope = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[MutableMapping[str, Any]]]
Send = Callable[[MutableMapping[str, Any]], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]

RETRY_AFTER_SECONDS = "10"


def _import_real_app() -> ASGIApp:
    # heavy: this is the import that takes about a minute at 0.1 CPU
    from mealsight.api.app import app

    return app


class Boot:
    def __init__(self, load: Callable[[], ASGIApp] = _import_real_app) -> None:
        self._load = load
        self._real: ASGIApp | None = None
        self._lifespan_ctx: Any = None
        self._error: str | None = None
        self._task: asyncio.Task[None] | None = None
        self._started_at = time.monotonic()

    # ---- ASGI entry ----------------------------------------------------------------------------------

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self._handle_lifespan(receive, send)
        elif self._real is not None:
            await self._real(scope, receive, send)
        elif scope["type"] == "websocket":
            await receive()  # the connect event
            await send({"type": "websocket.close", "code": 1013})
        else:
            await self._answer_while_loading(scope, send)

    # ---- lifespan: open the port now, load in the background ------------------------------------------

    async def _handle_lifespan(self, receive: Receive, send: Send) -> None:
        while True:
            message = await receive()
            if message["type"] == "lifespan.startup":
                self._started_at = time.monotonic()
                self._task = asyncio.create_task(self._load_real_app())
                await send({"type": "lifespan.startup.complete"})
            elif message["type"] == "lifespan.shutdown":
                if self._task is not None:
                    self._task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await self._task
                if self._lifespan_ctx is not None:
                    await self._lifespan_ctx.__aexit__(None, None, None)
                await send({"type": "lifespan.shutdown.complete"})
                return

    async def _load_real_app(self) -> None:
        try:
            real = await asyncio.to_thread(self._load)
            router = getattr(real, "router", None)
            if (
                router is not None
            ):  # run the real app's own lifespan (it starts the MCP servers in the background)
                self._lifespan_ctx = router.lifespan_context(real)
                await self._lifespan_ctx.__aenter__()
            self._real = real
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self._error = f"{type(exc).__name__}: {exc}"

    # ---- what a request gets while the real application is not loaded --------------------------------

    @property
    def _elapsed(self) -> float:
        return round(time.monotonic() - self._started_at, 1)

    async def _answer_while_loading(self, scope: Scope, send: Send) -> None:
        path, method = scope.get("path", ""), scope.get("method", "GET")
        if method == "OPTIONS":
            await self._respond(
                send,
                204,
                None,
                extra=[(b"access-control-allow-methods", b"*"), (b"access-control-allow-headers", b"*")],
            )
        elif path == "/livez":
            await self._respond(send, 200, {"status": "alive"})
        elif path == "/health":
            failed = self._error is not None
            body: dict[str, Any] = {
                "status": "failed" if failed else "starting",
                "startup": {
                    "state": "failed" if failed else "starting",
                    "phase": "loading_application",
                    "elapsed_seconds": self._elapsed,
                    "attempt": 1,
                    "max_attempts": 1,
                    **({"last_error": self._error} if failed else {}),
                },
                "mcp_servers": {},
                "providers": {"mistral": {"status": "unknown"}, "groq": {"status": "unknown"}},
                "recipe_database": {"status": "failed" if failed else "starting"},
            }
            await self._respond(send, 503 if failed else 200, body)
        elif self._error is not None:
            await self._respond(
                send,
                503,
                {
                    "code": "service_failed",
                    "message": f"MealSight could not load ({self._error}). It needs a restart.",
                    "trace_id": None,
                },
            )
        else:
            await self._respond(
                send,
                503,
                {
                    "code": "service_starting",
                    "message": f"MealSight is still loading ({self._elapsed:.0f} s so far). "
                    "On a host with little CPU this can take a minute or more. "
                    "Nothing is wrong; try again shortly.",
                    "trace_id": None,
                },
                extra=[(b"retry-after", RETRY_AFTER_SECONDS.encode())],
            )

    @staticmethod
    async def _respond(
        send: Send,
        status: int,
        body: dict[str, Any] | None,
        extra: list[tuple[bytes, bytes]] | None = None,
    ) -> None:
        payload = b"" if body is None else json.dumps(body).encode()
        headers = [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(payload)).encode()),
            (b"access-control-allow-origin", b"*"),
            *(extra or []),
        ]
        await send({"type": "http.response.start", "status": status, "headers": headers})
        await send({"type": "http.response.body", "body": payload})


app = Boot()
