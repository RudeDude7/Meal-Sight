"""The swap picker's list: every eligible recipe for a day, cookable first."""

from __future__ import annotations

from typing import Any

from mealsight.agent.mcp_client import ToolCallResult
from mealsight.agent.meal_planner import list_recipe_options
from tests.test_agent.test_meal_planner import _standard_manager


def _manager(count: int, **kwargs: Any) -> Any:
    return _standard_manager([(f"r{i}", f"cuisine{i}") for i in range(count)], **kwargs)


async def test_lists_every_eligible_recipe_with_what_the_picker_shows() -> None:
    result = await list_recipe_options(manager=_manager(6, missing={}))

    assert result["considered"] == 6 and len(result["options"]) == 6
    first = result["options"][0]
    assert set(first) == {
        "recipe_id",
        "name",
        "cuisine",
        "cook_time_minutes",
        "match_score",
        "can_cook",
        "protein_type",
        "missing_count",
    }


async def test_cookable_recipes_come_first() -> None:
    result = await list_recipe_options(manager=_manager(5, missing={"r0": ["saffron"], "r1": ["mace"]}))

    cookable = [o["can_cook"] for o in result["options"]]
    assert cookable == sorted(cookable, reverse=True)
    assert {o["recipe_id"] for o in result["options"] if not o["can_cook"]} == {"r0", "r1"}


async def test_recipes_already_in_the_plan_are_left_out() -> None:
    result = await list_recipe_options(manager=_manager(5, missing={}), exclude_recipe_ids=["r1", "r3"])
    assert {o["recipe_id"] for o in result["options"]} == {"r0", "r2", "r4"}


async def test_nothing_eligible_is_an_empty_list_not_an_error() -> None:
    manager = _manager(3, missing={})
    manager._responses[("recipe_engine", "search_recipes")] = ToolCallResult(
        success=True, data={"results": [], "total_matched": 0}
    )
    result = await list_recipe_options(manager=manager, max_cook_time_minutes=1)
    assert result == {"options": [], "considered": 0}
