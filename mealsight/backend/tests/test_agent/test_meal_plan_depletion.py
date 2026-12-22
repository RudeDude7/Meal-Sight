"""A plan's days draw on the same pantry, so cookability is judged against what earlier days leave.

Three days that each need the two eggs the pantry holds: the first can be cooked, the others cannot, and
the plan says what runs out and on which day.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from mealsight.agent.mcp_client import ToolCallResult
from mealsight.agent.meal_planner import generate_meal_plan
from mealsight.planning import PlanDaySpec
from tests.test_agent.test_meal_planner import FakeManager, _standard_manager

TODAY = date(2026, 12, 14)


def _manager(eggs: float | None = 2, recipes: int = 3) -> FakeManager:
    manager = _standard_manager([(f"r{i}", f"cuisine{i}") for i in range(recipes)], missing={})

    def match(args: dict[str, Any]) -> ToolCallResult:
        return ToolCallResult(
            success=True,
            data={
                "match_score": 0.9,
                "can_cook": True,
                "matched_items": [{"name": "egg", "recipe_name": "Eggs", "importance": "critical"}],
                "substitutable_items": [],
                "partial_matches": [],
                "missing_items": [],
                "critical_missing": [],
                "summary": "",
            },
        )

    def get_recipe(args: dict[str, Any]) -> ToolCallResult:
        return ToolCallResult(
            success=True,
            data={
                "id": args["recipe_id"],
                "name": args["recipe_id"],
                "servings_base": 2,
                "ingredients": [{"name": "Eggs", "quantity": 2, "unit": None, "importance": "critical"}],
            },
        )

    manager._responses[("recipe_engine", "match_ingredients")] = match
    manager._responses[("recipe_engine", "get_recipe")] = get_recipe
    manager._responses[("pantry_manager", "get_pantry")] = ToolCallResult(
        success=True, data={"items": [{"name": "egg", "quantity": eggs, "unit": None}], "count": 1}
    )
    return manager


async def _plan(manager: FakeManager, days: int = 3, **kwargs: Any) -> dict[str, Any]:
    return await generate_meal_plan(days=days, servings=2, today=TODAY, manager=manager, **kwargs)


async def test_two_eggs_cook_one_day_of_three() -> None:
    plan = await _plan(_manager(2))

    cookable = [d["can_cook"] for d in plan["days"]]
    assert cookable == [True, False, False]
    assert plan["readiness"] == {"planned_days": 3, "cookable_days": 1, "needs_shopping_days": [1, 2]}
    second = plan["days"][1]["runs_out"][0]
    assert (second["name"], second["need"], second["left"], second["used_by"]) == ("Eggs", 2.0, 0.0, [0])
    assert plan["days"][0]["runs_out"] == []


async def test_six_eggs_cook_all_three() -> None:
    plan = await _plan(_manager(6))

    assert [d["can_cook"] for d in plan["days"]] == [True, True, True]
    assert plan["readiness"]["cookable_days"] == 3


async def test_the_shopping_list_buys_what_runs_out() -> None:
    manager = _manager(2)

    await _plan(manager)

    call = [c for c in manager.calls if c[1] == "create_grocery_list"][-1]
    by_recipe = {e["recipe_name"]: e["missing_ingredients"] for e in call[2]["missing_by_recipe"]}
    assert "Eggs" not in [m["name"] for m in by_recipe["r0"]]
    short = [m for name, lines in by_recipe.items() for m in lines if m["name"] == "Eggs"]
    assert [m["quantity"] for m in short] == [2.0, 2.0]


async def test_dropping_the_days_that_run_out_leaves_a_plan_that_is_all_cookable() -> None:
    plan = await _plan(_manager(2))
    specs = [
        PlanDaySpec(state="locked", recipe_id=d["recipe_id"], recipe_name=d["recipe_name"])
        if d["can_cook"]
        else PlanDaySpec(state="off")
        for d in plan["days"]
    ]

    smaller = await _plan(_manager(2), day_specs=specs)

    assert smaller["readiness"]["cookable_days"] == smaller["readiness"]["planned_days"] == 1


async def test_a_day_with_the_row_counted_but_no_amount_is_never_flagged() -> None:
    plan = await _plan(_manager(None))

    assert [d["can_cook"] for d in plan["days"]] == [True, True, True]


async def test_off_and_cooked_days_do_not_draw() -> None:
    plan = await _plan(_manager(2), day_specs=[PlanDaySpec(state="off"), PlanDaySpec(), PlanDaySpec()])

    assert [d["state"] for d in plan["days"]] == ["off", "planned", "planned"]
    assert [d["can_cook"] for d in plan["days"] if d["state"] == "planned"] == [True, False]


async def test_a_day_waiting_on_saffron_still_takes_the_eggs_so_the_list_buys_them() -> None:
    """Day 0 needs saffron (not held) and 2 eggs; day 1 needs 2 eggs; the pantry holds 2 eggs."""
    manager = _manager(2, recipes=2)

    def match(args: dict[str, Any]) -> ToolCallResult:
        missing = ["saffron"] if args["recipe_id"] == "r0" else []
        return ToolCallResult(
            success=True,
            data={
                "match_score": 0.7,
                "can_cook": not missing,
                "matched_items": [{"name": "egg", "recipe_name": "Eggs", "importance": "critical"}],
                "substitutable_items": [],
                "partial_matches": [],
                "missing_items": [{"name": n, "importance": "important"} for n in missing],
                "critical_missing": [],
                "summary": "",
            },
        )

    base_recipe = manager._responses[("recipe_engine", "get_recipe")]

    def recipe(args: dict[str, Any]) -> ToolCallResult:
        result = base_recipe(args)  # type: ignore[operator]
        if args["recipe_id"] == "r0":
            result.data["ingredients"].append(  # type: ignore[index]
                {"name": "saffron", "quantity": 1, "unit": "pinch", "importance": "important"}
            )
        return result

    manager._responses[("recipe_engine", "match_ingredients")] = match
    manager._responses[("recipe_engine", "get_recipe")] = recipe
    specs = [
        PlanDaySpec(state="locked", recipe_id="r0", recipe_name="r0"),
        PlanDaySpec(state="locked", recipe_id="r1", recipe_name="r1"),
    ]

    plan = await _plan(manager, days=2, day_specs=specs)

    # The figure for today does not move: day 0 waits on saffron, day 1 can be cooked now.
    assert plan["readiness"] == {"planned_days": 2, "cookable_days": 1, "needs_shopping_days": [0]}
    assert [d["can_cook"] for d in plan["days"]] == [False, True]
    assert plan["days"][1]["runs_out"] == []
    # What to buy for the whole plan does: day 1 has no eggs left once day 0 is cooked.
    assert [r["name"] for r in plan["days"][1]["runs_out_when_cooked"]] == ["Eggs"]
    call = [c for c in manager.calls if c[1] == "create_grocery_list"][-1]
    by_recipe = {e["recipe_name"]: e["missing_ingredients"] for e in call[2]["missing_by_recipe"]}
    assert [m["name"] for m in by_recipe["r0"]] == ["saffron"]
    assert [(m["name"], m["quantity"]) for m in by_recipe["r1"]] == [("Eggs", 2.0)]
    assert plan["total_distinct_ingredients"] == 2
