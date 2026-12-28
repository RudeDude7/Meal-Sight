"""A stop signal must end the process in bounded time, whatever is connected.

Render sends SIGTERM on every deploy and kills what has not exited. uvicorn answers SIGTERM by closing its
connections and waiting for every running request task to finish BEFORE the lifespan shutdown (the MCP
servers, the databases) runs. A WebSocket handler waiting for the next message of a run that is silent never
notices the client has gone, so that wait never ends and the process is killed mid-way instead."""

from __future__ import annotations

import asyncio
import socket
import threading
import time
from contextlib import closing

import uvicorn
import websockets
from fastapi import FastAPI

from mealsight.api.routers.ws import router
from mealsight.api.sessions import SessionStore


def _free_port() -> int:
    with closing(socket.socket()) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


async def _stop_with_a_silent_run_connected(**config: object) -> float | None:
    """Seconds the server took to stop after being asked to, or None when it had not stopped after 12 s."""
    app = FastAPI()
    sessions = SessionStore()
    app.state.sessions = sessions
    app.include_router(router)
    session = sessions.create()  # a run that is pending and says nothing: nothing will ever be emitted
    port = _free_port()
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", lifespan="off", **config)  # type: ignore[arg-type]
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        await asyncio.sleep(0.05)
    async with websockets.connect(f"ws://127.0.0.1:{port}/ws/{session.session_id}"):
        await asyncio.sleep(0.5)
        asked = time.monotonic()
        server.should_exit = True  # exactly what SIGTERM does
        await asyncio.get_running_loop().run_in_executor(None, thread.join, 12)
        took = None if thread.is_alive() else time.monotonic() - asked
        if thread.is_alive():
            server.force_exit = True
            thread.join(5)
        return took


async def test_a_silent_run_with_a_viewer_connected_does_not_stop_the_server_from_stopping() -> None:
    took = await _stop_with_a_silent_run_connected()
    assert took is not None, "the server was still running 12 s after being asked to stop"
    assert took < 5
