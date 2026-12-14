"""Leftovers through generate_meal_plan: servings, shopping quantities, the source day's fate, nutrition."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from mealsight.agent.mcp_client import ToolCallResult
from mealsight.agent.meal_planner import generate_meal_plan
from mealsight.planning import PlanDaySpec
from tests.test_agent.test_meal_planner import FakeManager, _standard_manager

TODAY = date(2026, 12, 14)  # a Monday
OPEN = PlanDaySpec(state="open")


def _left(src: int) -> PlanDaySpec:
    return PlanDaySpec(state="leftover", source_index=src)


def _manager(missing: dict[str, list[str]] | None = None) -> FakeManager:
    return _standard_manager([(f"r{i}", f"cuisine{i}") for i in range(6)], missing=missing or {})


async def _plan(manager: FakeManager, specs: list[PlanDaySpec], **kw: Any) -> dict[str, Any]:
    return await generate_meal_plan(
        days=len(specs),
        servings=2,
        day_specs=specs,
        today=TODAY,
        manager=manager,
        **kw,  # type: ignore[arg-type]
    )


async def test_the_source_day_cooks_for_both_days_and_the_leftover_day_cooks_nothing() -> None:
    result = await _plan(_manager(), [OPEN, _left(0), OPEN])

    source, leftover, other = result["days"]
    assert source["state"] == "planned" and source["servings"] == 4 and source["portions"] == 2
    assert source["leftover_days"] == ["2026-12-15"]
    assert leftover["state"] == "leftover" and leftover["source_index"] == 0
    assert leftover["recipe_id"] == source["recipe_id"] and leftover["servings"] == 2
    assert other["servings"] == 2
    assert result["nutrition_summary"]["cooking_days"] == 2
    assert result["nutrition_summary"]["eating_days"] == 3


async def test_the_shopping_list_buys_for_the_doubled_cook_and_the_leftover_day_is_not_filled() -> (
    None
):
    manager = _manager({f"r{i}": ["saffron"] for i in range(6)})
    result = await _plan(manager, [OPEN, _left(0), OPEN])

    recipes = [c for c in manager.calls if c[1] == "create_grocery_list"]
    entries = recipes[0][2]["missing_by_recipe"]
    assert len(entries) == 2  # two cooks, not three
    by_recipe = {e["recipe_id"]: e["missing_ingredients"][0]["quantity"] for e in entries}
    source_id = result["days"][0]["recipe_id"]
    other_id = result["days"][2]["recipe_id"]
    # servings_base is 2 in the fake: 4 servings is x2, 2 servings is x1
    assert by_recipe[source_id] == 2 * by_recipe[other_id]


async def test_nutrition_is_asked_for_the_cook_and_counted_on_both_eating_days() -> None:
    manager = _manager()

    def nutrition(_args: dict[str, Any]) -> ToolCallResult:
        return ToolCallResult(
            success=True,
            data={
                "calories": 500.0,
                "protein_g": 20.0,
                "carbs_g": 0,
                "fat_g": 0,
                "fiber_g": 0,
                "sodium_mg": 0,
                "ingredients_covered": 5,
                "ingredients_total": 5,
            },
        )

    manager._responses[("recipe_engine", "calculate_nutrition")] = nutrition
    result = await _plan(manager, [OPEN, _left(0)])

    summary = result["nutrition_summary"]
    assert summary["confidence"] == "complete" and summary["total_calories"] == 1000
    asked = [c for c in manager.calls if c[1] == "calculate_nutrition"]
    assert len(asked) == 1  # one cook, one lookup


async def test_removing_the_source_turns_the_leftover_day_into_a_cook_day_with_a_notice() -> None:
    result = await _plan(_manager(), [PlanDaySpec(state="off"), _left(0), OPEN])

    assert [d["state"] for d in result["days"]] == ["off", "planned", "planned"]
    assert "cook day again" in result["leftover_notices"][0]


async def test_swapping_the_source_keeps_the_leftover_day_and_the_doubled_servings() -> None:
    manager = _manager()
    first = await _plan(manager, [OPEN, _left(0), OPEN])
    old = first["days"][0]["recipe_id"]

    swapped = await _plan(manager, [OPEN, _left(0), OPEN], exclude_recipe_ids=[old])

    assert swapped["days"][0]["recipe_id"] != old
    assert swapped["days"][0]["servings"] == 4
    assert swapped["days"][1]["state"] == "leftover"
    assert swapped["days"][1]["recipe_id"] == swapped["days"][0]["recipe_id"]


async def test_a_cooked_source_keeps_its_leftover_day_and_still_reports_the_doubled_servings() -> None:
    specs = [PlanDaySpec(state="done", recipe_id="r1", recipe_name="r1"), _left(0), OPEN]
    result = await _plan(_manager(), specs)

    assert result["days"][0]["state"] == "done" and result["days"][0]["servings"] == 4
    assert result["days"][1]["state"] == "leftover"


async def test_a_leftover_day_never_touches_the_pantry_or_any_write_tool() -> None:
    manager = _manager()
    await _plan(manager, [OPEN, _left(0)])

    writes = {"add_pantry_items", "update_pantry_item", "delete_pantry_items", "log_meal", "update_pantry"}
    assert writes.isdisjoint({tool for _, tool, _ in manager.calls})


async def test_a_chain_is_refused() -> None:
    with pytest.raises(ValueError, match="itself leftovers"):
        await _plan(_manager(), [OPEN, _left(0), _left(1)])
