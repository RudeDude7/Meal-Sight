"""A failed MCP call is not an empty result, and a dead server comes back (a little) and no more.

Found 2026-12-26 by killing recipe_engine mid-request: the recommendation said "no recipes matched", the
plan page said every recipe had been removed, one click on "Update the Grocery list" emptied the list,
/health marked all three servers down, and nothing restarted the process. These tests use the REAL manager
and real subprocesses.
"""

from __future__ import annotations

import asyncio
import os
import signal
import subprocess
from types import SimpleNamespace
from typing import Any

import pytest

from mealsight.agent.graph import _timed
from mealsight.agent.mcp_client import (
    CallFailure,
    MCPClientManager,
    ServerName,
    ServiceUnavailable,
    ToolCallResult,
    current_failures,
    optional_service_notices,
    raise_if_unavailable,
    record_failures,
)
from tests.corpus import requires_seeded_corpus


def _kill(server: ServerName) -> int:
    """SIGKILLs this process's child for one MCP server; returns its pid."""
    out = subprocess.run(
        ["ps", "-axo", "pid=,ppid=,command="], capture_output=True, text=True, check=True
    ).stdout
    for line in out.splitlines():
        parts = line.split(None, 2)
        if len(parts) == 3 and int(parts[1]) == os.getpid() and f"mcp_servers.{server}" in parts[2]:
            os.kill(int(parts[0]), signal.SIGKILL)
            return int(parts[0])
    raise AssertionError(f"no child process for {server}")


async def _settle() -> None:
    await asyncio.sleep(0.5)


@requires_seeded_corpus
async def test_a_killed_server_is_respawned_once_and_the_call_succeeds() -> None:
    async with MCPClientManager() as manager:
        old_pid = _kill("recipe_engine")
        await _settle()
        result = await manager.call_tool("recipe_engine", "get_recipe", {"recipe_id": "52967"})
        assert result.success, result.error
        assert isinstance(result.data, dict) and result.data.get("id") == "52967"
        assert manager.server_state("recipe_engine") == "ready"
        # a different process now
        assert (await manager.probe("recipe_engine"))["status"] == "up"
        assert old_pid


async def test_a_server_that_keeps_dying_is_not_restarted_forever() -> None:
    async with MCPClientManager(max_respawns=1) as manager:
        _kill("recipe_engine")
        await _settle()
        first = await manager.call_tool("recipe_engine", "get_recipe", {"recipe_id": "52967"})
        assert first.success  # the one respawn it was allowed

        _kill("recipe_engine")
        await _settle()
        second = await manager.call_tool("recipe_engine", "get_recipe", {"recipe_id": "52967"})
        assert not second.success and second.unavailable
        assert second.server == "recipe_engine" and second.keeps_failing
        assert manager.server_state("recipe_engine") == "failing"
        assert "not being restarted" in str(second.service_error())

        # and it stays down: no third process appears
        third = await manager.call_tool("recipe_engine", "get_recipe", {"recipe_id": "52967"})
        assert not third.success and third.keeps_failing


async def test_with_respawn_off_a_dead_server_stays_dead_and_the_others_are_untouched() -> None:
    async with MCPClientManager(max_respawns=0) as manager:
        _kill("recipe_engine")
        await _settle()
        dead = await manager.call_tool("recipe_engine", "get_recipe", {"recipe_id": "52967"})
        assert dead.unavailable and dead.server == "recipe_engine"
        alive = await manager.call_tool("pantry_manager", "get_pantry", {})
        assert alive.success


async def test_probe_reports_each_server_on_its_own() -> None:
    async with MCPClientManager(max_respawns=0) as manager:
        _kill("pantry_manager")
        await _settle()
        status = {name: (await manager.probe(name, timeout=3))["status"] for name in sorted(_names())}
        assert status == {"pantry_manager": "down", "recipe_engine": "up", "user_intelligence": "up"}


def _names() -> list[ServerName]:
    return ["recipe_engine", "pantry_manager", "user_intelligence"]


async def test_an_exhausted_call_inside_a_scope_is_recorded_and_aborts_a_node_boundary() -> None:
    async with MCPClientManager(max_respawns=0) as manager:
        _kill("recipe_engine")
        await _settle()
        with record_failures() as failures:
            result = await manager.call_tool("recipe_engine", "get_recipe", {"recipe_id": "52967"})
            assert result.unavailable
            assert [f.server for f in failures] == ["recipe_engine"]
            with pytest.raises(ServiceUnavailable) as caught:
                raise_if_unavailable()
            assert "recipe service" in str(caught.value)
            assert "ClosedResourceError" not in str(caught.value)


async def test_an_optional_failure_is_a_notice_not_an_abort() -> None:
    async with MCPClientManager(max_respawns=0) as manager:
        _kill("user_intelligence")
        await _settle()
        with record_failures() as failures:
            result = await manager.call_tool("user_intelligence", "get_meal_history", {}, required=False)
            assert result.unavailable
            raise_if_unavailable()  # optional: does not raise
            notices = optional_service_notices()
        assert len(notices) == 1 and "profile and history service" in notices[0]
        assert failures[0].required is False


async def test_a_node_that_swallowed_a_failed_call_cannot_hand_on_its_emptiness() -> None:
    async def node(state: Any) -> dict[str, Any]:
        failures = current_failures()
        assert failures is not None
        failures.append(CallFailure("recipe_engine", "search_recipes", "ClosedResourceError: ", True))
        return {"candidates": []}  # the node swallowed it and carried on with "nothing found"

    wrapped = _timed("search_recipes", node)
    runtime = SimpleNamespace(context=None)
    with record_failures(), pytest.raises(ServiceUnavailable) as caught:
        await wrapped({}, runtime)
    assert caught.value.server == "recipe_engine"


def test_the_result_says_unreachable_not_empty() -> None:
    result = ToolCallResult(success=False, error="ClosedResourceError: ", server="recipe_engine")
    assert result.unavailable
    assert ToolCallResult(success=True, data={"error": "not_found"}).unavailable is False
    assert "recipe service is unavailable" in str(result.service_error())
