"""An unreachable service is reported as unreachable, everywhere the API used to read it as "nothing there".

These use a manager double that records failed calls the way the real MCPClientManager does
(record_call_failure), so the routers see exactly what they would see with a dead process.
"""

from __future__ import annotations

from typing import Any

from mealsight.agent.mcp_client import ToolCallResult, record_call_failure
from tests.test_api.test_app import FakeManager, _meal_plan_manager, running_client
from tests.test_api.test_kept_api import _manager as _kept_manager

POOL = [(f"r{i}", f"cuisine{i}") for i in range(6)]


class DeadServerManager(FakeManager):
    """FakeManager where every call to the listed servers fails the way a dead process does."""

    def __init__(self, base: FakeManager, dead: set[str]) -> None:
        super().__init__(responses=base._responses)
        self.dead = dead

    async def call_tool(
        self, server: str, tool_name: str, arguments: dict[str, Any] | None = None, *, required: bool = True
    ) -> ToolCallResult:
        if server in self.dead:
            record_call_failure(server, tool_name, "ClosedResourceError: ", required)
            return ToolCallResult(success=False, error="ClosedResourceError: ", server=server)
        return await super().call_tool(server, tool_name, arguments, required=required)


async def test_a_plan_with_the_recipe_service_dead_is_503_not_a_plan_of_removed_recipes() -> None:
    manager = DeadServerManager(_meal_plan_manager(POOL), {"recipe_engine"})
    async with running_client(manager) as (client, _m):
        response = await client.post("/api/meal-plan", json={"days": 3, "servings": 2})
    body = response.json()
    assert response.status_code == 503
    assert body["code"] == "service_unavailable" and body["server"] == "recipe_engine"
    assert "recipe service is unavailable" in body["message"]
    assert "ClosedResourceError" not in body["message"]  # a person can read it
    assert "plan_unsatisfiable" not in str(body)


async def test_a_locked_day_whose_recipe_cannot_be_fetched_is_not_reported_as_removed() -> None:
    manager = DeadServerManager(_meal_plan_manager(POOL), {"recipe_engine"})
    day_specs = [{"state": "locked", "recipe_id": "r0", "recipe_name": "r0"}, {"state": "open"}]
    async with running_client(manager) as (client, _m):
        response = await client.post("/api/meal-plan", json={"days": 2, "day_specs": day_specs})
    assert response.status_code == 503
    assert "no longer in the recipe database" not in response.text


async def test_a_plan_with_the_pantry_service_dead_is_503_naming_the_pantry() -> None:
    manager = DeadServerManager(_meal_plan_manager(POOL), {"pantry_manager"})
    async with running_client(manager) as (client, _m):
        response = await client.post("/api/meal-plan", json={"days": 3, "servings": 2})
    assert response.status_code == 503
    assert "pantry service" in response.json()["message"]


class HistoryDown(FakeManager):
    """Only the OPTIONAL reads (history, repetition) fail: the saved profile and the pantry answer."""

    OPTIONAL = ("get_meal_history", "get_interaction_history", "check_repetition")

    def __init__(self, base: FakeManager) -> None:
        super().__init__(responses=base._responses)

    async def call_tool(
        self, server: str, tool_name: str, arguments: dict[str, Any] | None = None, *, required: bool = True
    ) -> ToolCallResult:
        if tool_name in self.OPTIONAL:
            record_call_failure(server, tool_name, "ClosedResourceError: ", required)
            return ToolCallResult(success=False, error="ClosedResourceError: ", server=server)
        return await super().call_tool(server, tool_name, arguments, required=required)


async def test_history_being_down_degrades_the_plan_with_a_notice_and_is_not_an_error() -> None:
    async with running_client(HistoryDown(_meal_plan_manager(POOL))) as (client, _m):
        response = await client.post("/api/meal-plan", json={"days": 3, "servings": 2})
    assert response.status_code == 200
    notices = response.json()["service_notices"]
    assert len(notices) == 1 and "profile and history service" in notices[0]


async def test_kept_says_unreachable_not_that_the_recipe_is_gone() -> None:
    from tests.test_api.test_kept_api import _kept

    base = _kept_manager(kept=_kept(), missing=[], can_cook=True)
    manager = DeadServerManager(base, {"recipe_engine"})
    async with running_client(manager) as (client, _m):
        response = await client.get("/api/kept")
    assert response.status_code == 503
    assert response.json()["code"] == "service_unavailable"


async def test_updating_the_grocery_list_is_refused_while_a_day_could_not_be_read() -> None:
    manager = FakeManager()
    body = {
        "plan_id": "p1",
        "start_date": "2026-12-26",
        "end_date": "2026-12-30",
        "day_count": 5,
        "recipes": [],
        "sections": [],
        "unresolved_days": 5,
    }
    async with running_client(manager) as (client, _m):
        response = await client.put("/api/grocery-list/plan", json=body)
    assert response.status_code == 409
    assert response.json()["code"] == "plan_unresolved"
    assert "Grocery list was not changed" in response.json()["message"]
    assert manager.calls == []  # nothing was written, nothing was even asked


async def test_a_resolved_plan_still_updates_the_list() -> None:
    manager = FakeManager(
        responses={
            ("pantry_manager", "set_plan_grocery_list"): ToolCallResult(
                success=True, data={"id": 7, "status": "active", "sections": []}
            )
        }
    )
    body = {
        "plan_id": "p1",
        "start_date": "2026-12-26",
        "end_date": "2026-12-30",
        "day_count": 5,
        "recipes": ["Pierogi"],
        "sections": [],
    }
    async with running_client(manager) as (client, _m):
        response = await client.put("/api/grocery-list/plan", json=body)
    assert response.status_code == 200


def test_a_refused_run_is_serialized_as_a_refusal_with_its_reason() -> None:
    from mealsight.api.routers.recommend import _serialize_result

    result = _serialize_result(
        {  # type: ignore[arg-type]
            "terminal": True,
            "terminal_reason": "I couldn't use what you sent. No speech was detected in your voice memo.",
            "final_response": "I couldn't use what you sent. No speech was detected in your voice memo.",
        }
    )
    assert result["refusal"] == "I couldn't use what you sent. No speech was detected in your voice memo."
    assert "top_recommendation" not in result


def test_a_normal_run_has_no_refusal() -> None:
    from mealsight.api.routers.recommend import _serialize_result

    assert "refusal" not in _serialize_result({"final_response": "Cook the pierogi"})  # type: ignore[arg-type]
