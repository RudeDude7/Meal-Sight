"""A day keeps the servings it was planned for when the plan's default changes.

The plan's servings is a default for days nobody has fixed. A locked day carries its own figure (the spec's
`servings`), so changing the default and re-planning leaves it alone, and a cooked day shows what the meal
history recorded, not whatever the plan's number is now."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from pydantic import ValidationError

from mealsight.agent.meal_planner import generate_meal_plan
from mealsight.api.routers.meal_plan import PlanDayBody
from mealsight.planning import PlanDaySpec
from tests.test_agent.test_meal_planner import FakeManager, _standard_manager

TODAY = date(2026, 12, 14)
OPEN = PlanDaySpec(state="open")


def _manager() -> FakeManager:
    # Every recipe has one missing line of quantity 1 at the recipe's own base of 2 servings.
    return _standard_manager(
        [(f"r{i}", f"cuisine{i}") for i in range(6)], missing={f"r{i}": ["saffron"] for i in range(6)}
    )


def _locked(recipe_id: str, servings: int | None = None) -> PlanDaySpec:
    return PlanDaySpec(state="locked", recipe_id=recipe_id, recipe_name=recipe_id, servings=servings)


async def _plan(specs: list[PlanDaySpec], servings: int = 4, manager: FakeManager | None = None) -> Any:
    manager = manager or _manager()
    result = await generate_meal_plan(
        days=len(specs),
        servings=servings,
        day_specs=specs,
        today=TODAY,
        manager=manager,  # type: ignore[arg-type]
    )
    return result, manager


def _bought(manager: FakeManager) -> dict[str, float]:
    call = next(args for _server, tool, args in manager.calls if tool == "create_grocery_list")
    return {e["recipe_id"]: e["missing_ingredients"][0]["quantity"] for e in call["missing_by_recipe"]}


async def test_a_locked_day_keeps_its_own_servings_when_the_plan_default_is_different() -> None:
    result, manager = await _plan([_locked("r0", servings=2), OPEN], servings=4)

    locked, open_day = result["days"]
    assert locked["servings"] == 2 and locked["portions"] == 2
    assert open_day["servings"] == 4 and open_day["portions"] == 4
    # The shopping list is scaled per day: 2 servings is x1 of the recipe's base of 2, 4 servings is x2.
    bought = _bought(manager)
    assert bought["r0"] * 2 == bought[open_day["recipe_id"]]


async def test_a_locked_day_with_no_figure_takes_the_plans_servings_as_an_older_plan_does() -> None:
    result, _ = await _plan([_locked("r0"), OPEN], servings=3)

    assert [d["servings"] for d in result["days"]] == [3, 3]


async def test_leftover_days_come_on_top_of_a_days_own_servings() -> None:
    specs = [_locked("r0", servings=3), PlanDaySpec(state="leftover", source_index=0), OPEN]
    result, manager = await _plan(specs, servings=2)

    source, leftover, other = result["days"]
    assert source["portions"] == 3 and source["servings"] == 6
    assert leftover["servings"] == 3  # eats the source's own portions, not the plan's default
    assert other["servings"] == 2
    assert _bought(manager)["r0"] == 3.0  # 6 servings of a recipe whose base is 2


async def test_a_cooked_day_shows_what_was_recorded_and_nothing_is_added_to_it() -> None:
    # Cooked at 5 servings (history's figure); the plan's default is now 2, and a leftover day eats from it.
    specs = [
        PlanDaySpec(state="done", recipe_id="r0", recipe_name="r0", servings=5),
        PlanDaySpec(state="leftover", source_index=0),
    ]
    result, _ = await _plan(specs, servings=2)

    done, leftover = result["days"]
    assert done["state"] == "done" and done["servings"] == 5
    assert leftover["state"] == "leftover" and leftover["servings"] == 2


async def test_a_cooked_day_with_no_recorded_figure_falls_back_to_the_plan_number() -> None:
    specs = [PlanDaySpec(state="done", recipe_id="r0", recipe_name="r0"), OPEN]
    result, _ = await _plan(specs, servings=3)

    assert result["days"][0]["servings"] == 3


async def test_a_cooked_day_whose_recipe_is_gone_still_shows_its_recorded_servings() -> None:
    manager = _manager()
    plain_get_recipe = manager._responses[("recipe_engine", "get_recipe")]

    def get_recipe(args: dict[str, Any]) -> Any:
        if args["recipe_id"] == "gone":
            from mealsight.agent.mcp_client import ToolCallResult

            return ToolCallResult(success=False, error="not found")
        return plain_get_recipe(args) if callable(plain_get_recipe) else plain_get_recipe

    manager._responses[("recipe_engine", "get_recipe")] = get_recipe
    specs = [PlanDaySpec(state="done", recipe_id="gone", recipe_name="Old stew", servings=6), OPEN]
    result, _ = await _plan(specs, servings=2, manager=manager)

    assert result["days"][0]["state"] == "done" and result["days"][0]["servings"] == 6


def test_the_request_body_carries_a_days_servings_into_the_spec_and_refuses_nonsense() -> None:
    body = PlanDayBody(state="locked", recipe_id="r0", servings=3)
    assert PlanDaySpec(**body.model_dump()).servings == 3
    assert PlanDaySpec(**PlanDayBody(state="open").model_dump()).servings is None
    for bad in (0, -1, 25):
        with pytest.raises(ValidationError):
            PlanDayBody(state="locked", recipe_id="r0", servings=bad)
        with pytest.raises(ValidationError):
            PlanDaySpec(state="locked", recipe_id="r0", servings=bad)
