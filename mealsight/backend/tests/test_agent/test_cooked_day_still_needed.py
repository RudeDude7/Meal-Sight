"""A day cooked without something it was missing does not take that something off the shopping list.

Cooking can only take off what the pantry holds. A day marked "missing items" and cooked with an empty pantry
consumed nothing; its lines used to vanish from the list with the day, as if bought. Now the cook hands the
names back (`still_needed`) and the ones the pantry still lacks stay on the list."""

from __future__ import annotations

from datetime import date
from typing import Any

from mealsight.agent.meal_planner import generate_meal_plan
from mealsight.planning import PlanDaySpec
from tests.test_agent.test_meal_planner import FakeManager, _standard_manager

TODAY = date(2026, 12, 14)
OPEN = PlanDaySpec(state="open")


def _manager() -> FakeManager:
    # Every recipe has one missing line of quantity 1 at the recipe's own base of 2 servings.
    return _standard_manager(
        [(f"r{i}", f"cuisine{i}") for i in range(6)], missing={f"r{i}": ["saffron"] for i in range(6)}
    )


def _done(servings: int = 2, **fields: Any) -> PlanDaySpec:
    return PlanDaySpec(state="done", recipe_id="r0", recipe_name="r0", servings=servings, **fields)


async def _plan(specs: list[PlanDaySpec]) -> tuple[Any, FakeManager]:
    manager = _manager()
    result = await generate_meal_plan(
        days=len(specs),
        servings=2,
        day_specs=specs,
        today=TODAY,
        manager=manager,  # type: ignore[arg-type]
    )
    return result, manager


def _listed(manager: FakeManager) -> dict[str, list[str]]:
    call = next((args for _s, tool, args in manager.calls if tool == "create_grocery_list"), None)
    if call is None:
        return {}
    return {e["recipe_id"]: [m["name"] for m in e["missing_ingredients"]] for e in call["missing_by_recipe"]}


async def test_a_cooked_day_with_nothing_still_needed_asks_nothing_of_the_list_as_before() -> None:
    result, manager = await _plan([_done(), OPEN])

    assert "r0" not in _listed(manager)
    assert "still_needed" not in result["days"][0]


async def test_what_a_cooked_day_was_missing_stays_on_the_shopping_list() -> None:
    result, manager = await _plan([_done(still_needed=["saffron"]), OPEN])

    assert _listed(manager)["r0"] == ["saffron"]  # not bought, not used from stock: still to buy
    assert result["days"][0]["state"] == "done" and result["days"][0]["still_needed"] == ["saffron"]


async def test_a_name_the_pantry_now_holds_drops_off_because_it_was_bought_since() -> None:
    # "paprika" was missing at cook time but the recipe does not lack it now (it is not a missing line today)
    result, manager = await _plan([_done(still_needed=["paprika"]), OPEN])

    assert "r0" not in _listed(manager)
    assert "still_needed" not in result["days"][0]


async def test_only_the_names_that_were_missing_are_kept_and_the_spelling_does_not_matter() -> None:
    result, manager = await _plan([_done(still_needed=["Saffron", "paprika"]), OPEN])

    assert _listed(manager)["r0"] == ["saffron"]
    assert result["days"][0]["still_needed"] == ["saffron"]


async def test_the_list_quantity_is_for_the_servings_that_were_cooked() -> None:
    result, manager = await _plan([_done(servings=4, still_needed=["saffron"]), OPEN])

    call = next(args for _s, tool, args in manager.calls if tool == "create_grocery_list")
    entry = next(e for e in call["missing_by_recipe"] if e["recipe_id"] == "r0")
    assert entry["missing_ingredients"][0]["quantity"] == 2.0  # 4 servings of a recipe whose base is 2
    assert result["days"][0]["servings"] == 4


def test_the_request_body_carries_what_a_cooked_day_was_missing_into_the_spec_and_bounds_it() -> None:
    import pytest
    from pydantic import ValidationError

    from mealsight.api.routers.meal_plan import PlanDayBody

    body = PlanDayBody(state="done", recipe_id="r0", servings=2, still_needed=["saffron", "cardamom"])
    assert PlanDaySpec(**body.model_dump()).still_needed == ["saffron", "cardamom"]
    assert PlanDaySpec(**PlanDayBody(state="open").model_dump()).still_needed == []
    with pytest.raises(ValidationError):
        PlanDayBody(state="done", recipe_id="r0", still_needed=["x" * 81])
    with pytest.raises(ValidationError):
        PlanDayBody(state="done", recipe_id="r0", still_needed=["a"] * 101)
