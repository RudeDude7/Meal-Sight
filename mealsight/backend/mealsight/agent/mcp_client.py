"""MCPClientManager — launches all three MealSight MCP servers
(recipe_engine, pantry_manager, user_intelligence) as real stdio
subprocesses and holds their sessions open for the lifetime of one
recommendation.

call_tool(server, tool_name, arguments) is the single entry point every
agent node uses to reach any of the twenty-one tools across the three
servers — it never raises for a transport-level failure (one retry,
then a structured ToolCallResult with success=False). A server whose
process has died is respawned ONCE and the call retried (capped: a
server that keeps dying is not restarted forever).

A failed call is NOT an empty result. Callers that need to tell the two
apart read ToolCallResult.server/.unavailable; and inside a
record_failures() scope (every agent run and every plan evaluation) each
exhausted call is recorded, so the run can refuse to present an answer
built on a service it could not reach (see ServiceUnavailable).

Every call_tool invocation is also recorded in-memory (get_call_log) —
one entry per CALL (not per attempt), the same server/tool/duration_ms/
success shape already logged, plus how many attempts it took. present
(node 11) reads this to build processing_trace: a fresh
MCPClientManager is created per run_recommendation call (never a shared
singleton the way the LLM providers in mealsight.providers are), so
this call log is already correctly scoped to exactly one run with no
trace_id filtering needed.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import sys
import threading
import time
from collections import deque
from collections.abc import Iterator
from contextlib import AsyncExitStack, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, TextIO

import anyio
from fastmcp import Client
from fastmcp.client.transports import StdioTransport

from mealsight.utils.logging import get_logger

logger = get_logger("mealsight.agent.mcp_client")

# backend/mealsight/agent/mcp_client.py -> backend/
BACKEND_DIR = Path(__file__).resolve().parents[2]

ServerName = Literal["recipe_engine", "pantry_manager", "user_intelligence"]

# The tools each server is documented to expose (recipe_engine and
# pantry_manager: six each, phase 2.4/3.3; user_intelligence: ten —
# seven from phase 4.3 plus rate_meal added in the cook-confirmation
# phase, record_interaction/get_interaction_history added in the
# interaction-history phase, and remove_preference added in the
# profile/history frontend phase — it existed at the domain layer since
# phase 4.3 but was never actually registered as an MCP tool until then)
# — the health check below fails loudly if a server doesn't advertise
# every one of these, rather than letting a partially-broken server
# silently join the pool.
EXPECTED_TOOLS: dict[ServerName, frozenset[str]] = {
    "recipe_engine": frozenset(
        {
            "search_recipes",
            "get_recipe",
            "match_ingredients",
            "scale_recipe",
            "calculate_nutrition",
            "find_substitutions",
            "get_recipe_by_ingredients",
        }
    ),
    "pantry_manager": frozenset(
        {
            "update_pantry",
            "get_pantry",
            "remove_items",
            "flag_expiring",
            "create_grocery_list",
            "get_grocery_list",
            "log_waste",
            "get_waste_stats",
            "edit_pantry_item",
            "delete_pantry_items",
            "confirm_pantry_items",
        }
    ),
    "user_intelligence": frozenset(
        {
            "get_user_profile",
            "update_preferences",
            "remove_preference",
            "log_meal",
            "rate_meal",
            "get_meal_history",
            "check_repetition",
            "get_context_signals",
            "record_interaction",
            "get_interaction_history",
            "get_taste_insights",
        }
    ),
}

DEFAULT_CALL_TIMEOUT_SECONDS = 30.0
DEFAULT_STARTUP_TIMEOUT_SECONDS = 15.0
DEFAULT_MAX_RETRIES = 1

# Respawn policy: a dead server is restarted on demand, at most MAX_RESPAWNS times per RESPAWN_WINDOW_SECONDS,
# so a server that keeps dying is reported as failing and not restarted forever (no supervisor loop).
DEFAULT_MAX_RESPAWNS = 3
DEFAULT_RESPAWN_WINDOW_SECONDS = 300.0

# What a user is told when a service cannot be reached.
SERVICE_LABELS: dict[str, str] = {
    "recipe_engine": "recipe service",
    "pantry_manager": "pantry service",
    "user_intelligence": "profile and history service",
}


class ServiceUnavailable(RuntimeError):
    """A service the answer depends on could not be reached (not "found", not "empty": unreachable).

    The message is written for a person. server names which one, so a caller can say it."""

    def __init__(self, server: str, detail: str | None = None, *, keeps_failing: bool = False) -> None:
        label = SERVICE_LABELS.get(server, server)
        if keeps_failing:
            message = (
                f"The {label} has stopped several times in a row and is not being restarted again for now. "
                "Nothing was changed. Try again in a few minutes."
            )
        else:
            message = (
                f"The {label} is unavailable right now, so this could not be done. Try again in a moment."
            )
        super().__init__(message)
        self.server = server
        self.detail = detail
        self.keeps_failing = keeps_failing


class MCPServerStartupError(RuntimeError):
    """Raised by MCPClientManager.start() (and therefore __aenter__)
    when a server fails to start at all, or starts but is missing one
    or more of its expected tools. Names every failing server and the
    specific reason — never a bare "something went wrong" — and any
    server that DID start successfully before the failure is still
    torn down before this is raised, so a failed start never leaks a
    live subprocess."""


@dataclass(frozen=True, slots=True)
class ToolCallResult:
    """What call_tool always returns instead of either raising (for a
    transport failure) or handing back a raw, un-parsed protocol
    object. success=True means data holds the tool's own parsed JSON
    result (which may itself be one of mealsight.mcp_servers.errors'
    structured not_found/validation_error/internal_error shapes — that
    is a successful CALL that happens to report a business-level
    problem, not a transport failure, so it still comes back as
    success=True here); success=False means the call itself never
    completed, even after one retry, and error names why."""

    success: bool
    data: Any = None
    error: str | None = None
    # Which server the call was for, and whether it keeps failing (respawn refused). Set on failures.
    server: str | None = None
    keeps_failing: bool = False

    @property
    def unavailable(self) -> bool:
        """True when the service could not be reached: not the same as a tool answering "not found"."""
        return not self.success

    def service_error(self) -> ServiceUnavailable:
        return ServiceUnavailable(self.server or "service", self.error, keeps_failing=self.keeps_failing)


@dataclass(frozen=True, slots=True)
class CallFailure:
    """One exhausted tool call inside a record_failures() scope. required=False means the caller said it can
    do without the answer (and will say so); required=True (the default) means the run cannot be trusted."""

    server: str
    tool: str
    error: str | None
    required: bool
    keeps_failing: bool = False


_failures: ContextVar[list[CallFailure] | None] = ContextVar("mealsight_mcp_failures", default=None)


@contextmanager
def record_failures() -> Iterator[list[CallFailure]]:
    """Records every exhausted MCP call made in this scope (including from tasks it starts) into the list it
    yields. The agent runner and the plan generator use it, then call raise_if_unavailable()."""
    sink: list[CallFailure] = []
    token = _failures.set(sink)
    try:
        yield sink
    finally:
        _failures.reset(token)


def current_failures() -> list[CallFailure] | None:
    return _failures.get()


def record_call_failure(
    server: str, tool: str, error: str | None, required: bool = True, keeps_failing: bool = False
) -> None:
    """Notes one exhausted call in the current record_failures() scope (no-op outside one). The manager calls
    this; so do test doubles that stand in for it, so they fail the way the real one does."""
    sink = _failures.get()
    if sink is not None:
        sink.append(CallFailure(server, tool, error, required, keeps_failing))


def raise_if_unavailable(failures: list[CallFailure] | None = None) -> None:
    """Raises ServiceUnavailable for the first REQUIRED call that could not complete (no-op if none)."""
    sink = failures if failures is not None else _failures.get()
    for failure in sink or []:
        if failure.required:
            raise ServiceUnavailable(failure.server, failure.error, keeps_failing=failure.keeps_failing)


def optional_service_notices(failures: list[CallFailure] | None = None) -> list[str]:
    """One sentence per service whose OPTIONAL calls failed: what was left out, to be shown to the user."""
    sink = failures if failures is not None else _failures.get()
    seen: list[str] = []
    for failure in sink or []:
        if not failure.required and failure.server not in seen:
            seen.append(failure.server)
    return [
        f"The {SERVICE_LABELS.get(server, server)} was unavailable, so recent meals, ratings and habits "
        "were not taken into account."
        for server in seen
    ]


_DEAD_MARKERS = ("closed", "broken pipe", "not connected", "connection reset", "end of stream")


def _looks_dead(exc: BaseException) -> bool:
    """Whether the failure means the server PROCESS is gone (worth a respawn), not a slow or failed call."""
    if isinstance(
        exc,
        anyio.ClosedResourceError
        | anyio.BrokenResourceError
        | anyio.EndOfStream
        | BrokenPipeError
        | ConnectionError,
    ):
        return True
    if isinstance(exc, asyncio.TimeoutError | TimeoutError):
        return False
    text = f"{type(exc).__name__} {exc}".lower()
    return any(marker in text for marker in _DEAD_MARKERS)


class _StderrForwarder:
    """Captures a managed server's stderr into this project's own
    structured logger instead of either the default (fastmcp's own
    log_file default is sys.stderr passthrough — real output, but with
    no service attribution and no trace_id) or letting it go anywhere
    it could be silently lost (easy to happen under a test/CI harness
    that doesn't surface a subprocess's inherited stderr at all).

    StdioTransport's own log_file parameter is handed directly to the
    real subprocess as its stderr target, which means it has to be a
    genuine OS-backed file object (something with a real .fileno()) —
    a plain Python object with just a .write() method is NOT enough
    (confirmed the hard way: fastmcp's own subprocess creation raised
    "'_StderrForwarder' object has no attribute 'fileno'" the first
    time this was tried with a duck-typed stream). So this class opens
    a real OS pipe (os.pipe()), hands the write end — wrapped as a real
    file via os.fdopen, which does have a working fileno() — to
    StdioTransport as log_file, and reads the other end in a small
    background thread, forwarding each line to the real logger as it
    arrives. The thread is a daemon specifically so it can never block
    process shutdown even if it hasn't drained the pipe yet.
    """

    def __init__(self, server_name: str) -> None:
        self._server_name = server_name
        self._logger = get_logger(f"mealsight.agent.mcp_client.{server_name}")
        read_fd, write_fd = os.pipe()
        self._write_file: TextIO = os.fdopen(write_fd, "w")
        self._read_file: TextIO = os.fdopen(read_fd, "r")
        self._thread = threading.Thread(target=self._pump, daemon=True)
        self._thread.start()

    @property
    def file(self) -> TextIO:
        """The real, fileno()-backed file object to hand StdioTransport
        as log_file — the write end of the pipe."""
        return self._write_file

    def _pump(self) -> None:
        try:
            for raw_line in self._read_file:
                line = raw_line.rstrip("\n")
                if line:
                    self._logger.info("mcp_server_stderr", server=self._server_name, line=line)
        except ValueError:
            # The read end was closed out from under an in-flight
            # readline (a shutdown race, not a real error) — the loop
            # ending here is exactly the shutdown behavior wanted.
            pass

    def close(self) -> None:
        """Closes the write end so the subprocess (once it exits) and
        this forwarder's own background thread both see EOF and stop
        cleanly; then joins that thread briefly so shutdown() doesn't
        return while it's still mid-line."""
        self._write_file.close()
        self._thread.join(timeout=2.0)


class MCPClientManager:
    """Owns all three MCP server subprocesses for the lifetime of one
    recommendation. Use as an async context manager (`async with
    MCPClientManager() as manager:`), or call start()/shutdown()
    directly if you need finer control over the lifecycle."""

    def __init__(
        self,
        call_timeout_seconds: float = DEFAULT_CALL_TIMEOUT_SECONDS,
        startup_timeout_seconds: float = DEFAULT_STARTUP_TIMEOUT_SECONDS,
        max_retries: int = DEFAULT_MAX_RETRIES,
        env: dict[str, str] | None = None,
        max_respawns: int = DEFAULT_MAX_RESPAWNS,
        respawn_window_seconds: float = DEFAULT_RESPAWN_WINDOW_SECONDS,
    ) -> None:
        # Extra environment for the server subprocesses (merged over the default one). The eval harness
        # uses it to point the servers at throwaway pantry/profile databases instead of the real ones.
        self._env = dict(env) if env else None
        self._call_timeout_seconds = call_timeout_seconds
        self._startup_timeout_seconds = startup_timeout_seconds
        self._max_retries = max_retries
        self._clients: dict[ServerName, Client[Any]] = {}
        self._forwarders: dict[ServerName, _StderrForwarder] = {}
        # One exit stack PER server: one dead server can be closed and replaced without touching the others.
        self._stacks: dict[ServerName, AsyncExitStack] = {}
        self._started = False
        self._call_log: list[dict[str, Any]] = []
        self._max_respawns = max_respawns
        self._respawn_window_seconds = respawn_window_seconds
        self._respawn_times: dict[ServerName, deque[float]] = {name: deque() for name in EXPECTED_TOOLS}
        self._respawn_locks: dict[ServerName, asyncio.Lock] = {
            name: asyncio.Lock() for name in EXPECTED_TOOLS
        }
        self._gave_up: set[ServerName] = set()

    async def start(self) -> None:
        """Launches all three servers CONCURRENTLY (asyncio.gather, not
        one after another), waits for each to finish initializing, then
        runs a health check against each: list its tools, and confirm
        every name in EXPECTED_TOOLS[server] is actually present.

        Raises MCPServerStartupError, naming every failing server and
        why, if any server fails to start OR is missing expected
        tools — and tears down every server that did start successfully
        first, so a failed start never leaves an orphaned subprocess
        running. Idempotent: calling start() again after a successful
        start is a no-op.
        """
        if self._started:
            return

        server_names = list(EXPECTED_TOOLS)
        results = await asyncio.gather(
            *(self._start_one(name) for name in server_names), return_exceptions=True
        )
        failures = [
            f"{name}: {result}"
            for name, result in zip(server_names, results, strict=True)
            if isinstance(result, BaseException)
        ]
        if failures:
            await self.shutdown()
            raise MCPServerStartupError("One or more MCP servers failed to start: " + "; ".join(failures))

        self._started = True
        logger.info("mcp_manager_started", servers=server_names)

    def _subprocess_env(self) -> dict[str, str]:
        """The environment a server subprocess starts with: the PARENT's, plus any extra this manager was
        given. The stdio transport otherwise starts the child with only a handful of safe variables (HOME,
        PATH ...), so a server could read its API keys from a .env file but not from real environment
        variables: it failed to start under Docker, CI or anything that supplies secrets that way."""
        return {**os.environ, **(self._env or {})}

    async def _start_one(self, server_name: ServerName) -> None:
        forwarder = _StderrForwarder(server_name)
        self._forwarders[server_name] = forwarder
        transport = StdioTransport(
            command=sys.executable,
            args=["-m", f"mealsight.mcp_servers.{server_name}"],
            cwd=str(BACKEND_DIR),
            env=self._subprocess_env(),
            log_file=forwarder.file,
            keep_alive=True,
        )
        client: Client[Any] = Client(transport, timeout=self._startup_timeout_seconds)
        stack = AsyncExitStack()
        self._stacks[server_name] = stack
        await stack.enter_async_context(client)

        tools = await asyncio.wait_for(client.list_tools(), timeout=self._startup_timeout_seconds)
        found = {t.name for t in tools}
        missing = EXPECTED_TOOLS[server_name] - found
        if missing:
            raise MCPServerStartupError(
                f"{server_name} started but is missing expected tools "
                f"{sorted(missing)} (found: {sorted(found)})"
            )

        self._clients[server_name] = client
        logger.info("mcp_server_health_check_passed", server=server_name, tools=sorted(found))

    async def shutdown(self) -> None:
        """Terminates every subprocess and closes every session — even
        ones that never fully finished starting, since a partially-open
        AsyncExitStack still knows how to unwind whatever it managed to
        open. Idempotent: safe to call more than once, and safe to call
        even if start() itself raised."""
        for stack in list(self._stacks.values()):
            with contextlib.suppress(Exception):
                await stack.aclose()
        self._stacks.clear()
        self._clients.clear()
        for forwarder in self._forwarders.values():
            forwarder.close()
        self._forwarders.clear()
        self._started = False
        logger.info("mcp_manager_shutdown")

    async def __aenter__(self) -> MCPClientManager:
        await self.start()
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.shutdown()

    async def _close_server(self, server: ServerName) -> None:
        """Closes one server's session and subprocess, ignoring errors from a process that is already gone."""
        stack = self._stacks.pop(server, None)
        if stack is not None:
            with contextlib.suppress(Exception):
                await stack.aclose()
        self._clients.pop(server, None)
        forwarder = self._forwarders.pop(server, None)
        if forwarder is not None:
            forwarder.close()

    async def _respawn(self, server: ServerName, dead: Client[Any] | None) -> bool:
        """Replaces a dead server's process. True when a live client now exists for it.

        Capped: at most max_respawns per respawn_window_seconds, then it refuses (and says so in the log and
        the result) rather than restarting a server that keeps dying. No background loop: this only runs
        because a call just failed on a dead process."""
        async with self._respawn_locks[server]:
            current = self._clients.get(server)
            if current is not None and current is not dead:
                return True  # another caller already replaced it
            if self._max_respawns <= 0:
                return False  # respawn is switched off: the server is simply down, not "failing repeatedly"
            now = time.monotonic()
            times = self._respawn_times[server]
            while times and now - times[0] > self._respawn_window_seconds:
                times.popleft()
            if len(times) >= self._max_respawns:
                self._gave_up.add(server)
                logger.error(
                    "mcp_respawn_refused",
                    server=server,
                    respawns_in_window=len(times),
                    window_seconds=self._respawn_window_seconds,
                )
                return False
            times.append(now)
            logger.warning("mcp_server_respawning", server=server, respawn_number=len(times))
            await self._close_server(server)
            try:
                await self._start_one(server)
            except Exception as exc:
                logger.error("mcp_respawn_failed", server=server, error=f"{type(exc).__name__}: {exc}")
                await self._close_server(server)
                return False
            self._gave_up.discard(server)
            logger.warning("mcp_server_respawned", server=server)
            return True

    def server_state(self, server: ServerName) -> str:
        """ "ready", "stopped" (known dead, will respawn on next use) or "failing" (respawn cap reached)."""
        if server in self._gave_up:
            return "failing"
        return "ready" if server in self._clients else "stopped"

    async def call_tool(
        self,
        server: ServerName,
        tool_name: str,
        arguments: dict[str, Any] | None = None,
        *,
        required: bool = True,
    ) -> ToolCallResult:
        """The single entry point for calling any tool on any managed server.

        A call that fails is retried once. When the failure means the server PROCESS is gone, the server is
        respawned (capped) before that retry. If the retry also fails a ToolCallResult(success=False, ...)
        comes back instead of an exception, with server set and unavailable True: it is NOT an empty result
        and callers must not treat it as one. Inside a record_failures() scope the exhausted call is also
        recorded; required=False says the caller can do without the answer and will say it was left out.

        Raises ValueError immediately if server isn't one of the three managed servers (a typo in the CALLER).
        """
        if server not in EXPECTED_TOOLS or not self._started:
            # A typo'd name, or a manager that was shut down (a respawn into one would leak a process).
            raise ValueError(f"Unknown MCP server {server!r}; expected one of {sorted(EXPECTED_TOOLS)}.")

        last_error: str | None = None
        keeps_failing = False
        attempts = self._max_retries + 1
        duration_ms = 0.0

        for attempt in range(1, attempts + 1):
            client = self._clients.get(server)
            if client is None:
                # Known dead (an earlier respawn failed or was refused): try to bring it back, or give up.
                if not await self._respawn(server, dead=None):
                    keeps_failing = server in self._gave_up
                    last_error = last_error or f"{server} is not running"
                    break
                client = self._clients[server]
            started = time.monotonic()
            try:
                result = await asyncio.wait_for(
                    client.call_tool(tool_name, arguments or {}, timeout=self._call_timeout_seconds),
                    timeout=self._call_timeout_seconds,
                )
                duration_ms = round((time.monotonic() - started) * 1000, 2)
                logger.info(
                    "mcp_tool_call",
                    server=server,
                    tool=tool_name,
                    duration_ms=duration_ms,
                    success=True,
                    attempt=attempt,
                )
                self._call_log.append(
                    {
                        "server": server,
                        "tool": tool_name,
                        "duration_ms": duration_ms,
                        "success": True,
                        "attempts": attempt,
                    }
                )
                return ToolCallResult(success=True, data=result.data)
            except Exception as exc:
                duration_ms = round((time.monotonic() - started) * 1000, 2)
                last_error = f"{type(exc).__name__}: {exc}"
                logger.warning(
                    "mcp_tool_call_failed",
                    server=server,
                    tool=tool_name,
                    duration_ms=duration_ms,
                    success=False,
                    attempt=attempt,
                    error=last_error,
                )
                if _looks_dead(exc):
                    if await self._respawn(server, dead=client):
                        continue  # retry on the fresh process
                    keeps_failing = server in self._gave_up
                    break  # a dead process cannot answer a retry

        logger.error(
            "mcp_tool_call_exhausted",
            server=server,
            tool=tool_name,
            error=last_error,
            keeps_failing=keeps_failing,
        )
        self._call_log.append(
            {
                "server": server,
                "tool": tool_name,
                "duration_ms": duration_ms,
                "success": False,
                "attempts": attempts,
                "error": last_error,
            }
        )
        record_call_failure(server, tool_name, last_error, required, keeps_failing)
        return ToolCallResult(success=False, error=last_error, server=server, keeps_failing=keeps_failing)

    async def probe(self, server: ServerName, timeout: float = 3.0) -> dict[str, Any]:
        """What is actually true of ONE server right now: asks it for its tools, with its own short timeout.
        It reports; it does not repair (the next real call respawns a dead server)."""
        started = time.monotonic()
        client = self._clients.get(server)
        if client is None:
            state = self.server_state(server)
            return {
                "status": "down",
                "detail": "keeps stopping; not restarted" if state == "failing" else "stopped",
            }
        try:
            tools = await asyncio.wait_for(client.list_tools(), timeout=timeout)
        except Exception as exc:
            if self.server_state(server) == "failing":
                return {"status": "down", "detail": "stopped several times in a row; not being restarted"}
            return {"status": "down", "detail": f"{type(exc).__name__}: {exc}".strip(": ")}
        found = {t.name for t in tools}
        missing = EXPECTED_TOOLS[server] - found
        out: dict[str, Any] = {
            "status": "up" if not missing else "down",
            "tool_count": len(found),
            "response_ms": round((time.monotonic() - started) * 1000, 1),
        }
        if missing:
            out["missing_tools"] = sorted(missing)
        return out

    def get_call_log(self) -> list[dict[str, Any]]:
        """Every call_tool invocation this manager has made so far, one
        entry per call (not per attempt) — what present (node 11) reads
        to build the MCP portion of processing_trace."""
        return list(self._call_log)

    async def list_tool_inventory(self) -> dict[ServerName, list[str]]:
        """Returns {server: [tool names]} for every currently connected
        server. Not used by call_tool itself — this is for
        introspection/verification, the same thing this phase's own
        live verification prints directly."""
        inventory: dict[ServerName, list[str]] = {}
        for name, client in self._clients.items():
            tools = await client.list_tools()
            inventory[name] = sorted(t.name for t in tools)
        return inventory
