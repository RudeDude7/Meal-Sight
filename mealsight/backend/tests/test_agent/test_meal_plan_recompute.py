"""Every way of changing a plan goes through the same evaluation, so nothing derived from its recipes can
go stale.

The derived fields (the shopping list, how many distinct things are bought, what is shared across days, how
much the pantry can cook, the weekly nutrition) are checked after each kind of change against what the days
themselves say. That is the property the page relies on: a plan is never half-updated.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from mealsight.agent.meal_planner import generate_meal_plan
from mealsight.planning import PlanDaySpec
from tests.test_agent.test_meal_planner import _standard_manager

TODAY = date(2026, 12, 14)
DAYS = 6
# Recipes needing different things: some need nothing (cookable), some share an ingredient, some their own.
MISSING = {
    "r0": [],
    "r1": ["saffron"],
    "r2": ["saffron", "mace"],
    "r3": [],
    "r4": ["leek"],
    "r5": ["leek", "mace"],
    "r6": [],
    "r7": ["thyme"],
    "r8": ["thyme", "leek"],
    "r9": ["allspice"],
}


def _manager() -> Any:
    return _standard_manager([(f"r{i}", f"cuisine{i}") for i in range(10)], missing=MISSING)


async def _plan(
    manager: Any, specs: list[PlanDaySpec] | None = None, exclude: list[str] | None = None
) -> dict[str, Any]:
    return await generate_meal_plan(
        days=DAYS,
        servings=2,
        today=TODAY,
        manager=manager,
        day_specs=specs,
        exclude_recipe_ids=exclude,
        allow_partial=True,
    )


def _keep(
    plan: dict[str, Any], off: set[int] | None = None, open_: set[int] | None = None
) -> list[PlanDaySpec]:
    """Every day kept as it is, except the ones to open (chosen again) and the ones to turn off."""
    specs: list[PlanDaySpec] = []
    for day in plan["days"]:
        i = day["day_index"]
        if i in (open_ or set()):
            specs.append(PlanDaySpec(state="open"))
        elif i in (off or set()) or day["state"] == "off":
            specs.append(PlanDaySpec(state="off"))
        elif day["state"] == "leftover":
            specs.append(PlanDaySpec(state="leftover", source_index=day["source_index"]))
        elif day["state"] == "planned":
            specs.append(
                PlanDaySpec(state="locked", recipe_id=day["recipe_id"], recipe_name=day["recipe_name"])
            )
        else:
            specs.append(PlanDaySpec(state="open"))
    return specs


def _assert_consistent(plan: dict[str, Any], manager: Any) -> None:
    """The derived fields describe exactly the recipes the days hold."""
    planned = [d for d in plan["days"] if d["state"] == "planned"]
    buys = {n for d in planned for n in d["missing_ingredient_names"]}
    assert plan["total_distinct_ingredients"] == len(buys)
    assert plan["readiness"]["planned_days"] == len(planned)
    assert plan["readiness"]["cookable_days"] == sum(1 for d in planned if d["can_cook"])
    assert plan["readiness"]["needs_shopping_days"] == [d["day_index"] for d in planned if not d["can_cook"]]
    # What the shopping list was built from: the recipes now in the plan, and only those.
    grocery_calls = [a for s, t, a in manager.calls if t == "create_grocery_list"]
    if planned:
        sent = {e["recipe_id"] for e in grocery_calls[-1]["missing_by_recipe"]}
        assert sent == {d["recipe_id"] for d in planned}
    eating = sum(1 for d in plan["days"] if d["state"] in ("planned", "done", "leftover"))
    assert plan["nutrition_summary"]["eating_days"] == eating


async def test_every_kind_of_change_leaves_the_derived_fields_describing_the_new_recipes() -> None:
    manager = _manager()
    plan = await _plan(manager)
    _assert_consistent(plan, manager)
    first_buys = plan["total_distinct_ingredients"]

    # swap (a pick): one day opened with the recipe it had excluded
    swapped = await _plan(manager, _keep(plan, open_={2}), exclude=[plan["days"][2]["recipe_id"]])
    assert swapped["days"][2]["recipe_id"] != plan["days"][2]["recipe_id"]
    _assert_consistent(swapped, manager)

    # re-roll everything unlocked
    rerolled = await _plan(
        manager,
        [PlanDaySpec(state="open") for _ in range(DAYS)],
        exclude=[d["recipe_id"] for d in swapped["days"]],
    )
    assert {d.get("recipe_id") for d in rerolled["days"]}.isdisjoint(
        {d.get("recipe_id") for d in swapped["days"]}
    )
    _assert_consistent(rerolled, manager)

    # remove one day, then add a meal back into the slot
    removed = await _plan(manager, _keep(rerolled, off={1}))
    assert removed["days"][1]["state"] == "off"
    _assert_consistent(removed, manager)
    added = await _plan(manager, _keep(removed, open_={1}))
    assert added["days"][1]["state"] == "planned"
    _assert_consistent(added, manager)

    # leftovers: day 4 eats day 3's cook
    specs = _keep(added)
    specs[4] = PlanDaySpec(state="leftover", source_index=3)
    leftovers = await _plan(manager, specs)
    assert leftovers["days"][4]["state"] == "leftover"
    _assert_consistent(leftovers, manager)

    # "plan only the days I can cook": every day that needs shopping goes off
    shopping = {d["day_index"] for d in leftovers["days"] if d["state"] == "planned" and not d["can_cook"]}
    smaller = await _plan(manager, _keep(leftovers, off=shopping))
    assert smaller["readiness"]["cookable_days"] == smaller["readiness"]["planned_days"]
    _assert_consistent(smaller, manager)
    assert first_buys >= 0


async def test_the_partial_plan_option_follows_the_plan_through_remove_and_add_back() -> None:
    manager = _manager()
    plan = await _plan(manager)
    shopping = {d["day_index"] for d in plan["days"] if d["state"] == "planned" and not d["can_cook"]}
    assert shopping, "the pool must put at least one day that needs shopping in a six-day plan"

    smaller = await _plan(manager, _keep(plan, off=shopping))
    assert smaller["readiness"]["cookable_days"] == smaller["readiness"]["planned_days"]  # no option now

    # Give a day back: with the cookable recipes used up, what comes back needs shopping, and it says so.
    back = await _plan(manager, _keep(smaller, open_={min(shopping)}))
    assert back["readiness"]["planned_days"] == smaller["readiness"]["planned_days"] + 1
    assert back["readiness"]["cookable_days"] < back["readiness"]["planned_days"]


async def test_a_cooked_day_drops_out_of_the_derived_fields() -> None:
    manager = _manager()
    plan = await _plan(manager)
    specs = _keep(plan)
    done = plan["days"][1]
    specs[1] = PlanDaySpec(state="done", recipe_id=done["recipe_id"], recipe_name=done["recipe_name"])

    after = await _plan(manager, specs)

    assert after["days"][1]["state"] == "done"
    assert after["readiness"]["planned_days"] == plan["readiness"]["planned_days"] - 1
    _assert_consistent(after, manager)
