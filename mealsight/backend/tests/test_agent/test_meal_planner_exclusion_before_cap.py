"""What a re-roll excludes is dropped BEFORE the candidate pool is cut to its best forty.

Excluding after the cut shrinks a fixed top-40 until nothing is left (three re-rolls on a week,
measured). Applied before it, every re-roll draws from the best forty that remain, and a recipe that
cannot be chosen is never matched."""

from __future__ import annotations

from datetime import date
from typing import Any

from mealsight.agent.mcp_client import ToolCallResult
from mealsight.agent.meal_planner import MAX_PLANNING_CANDIDATES, generate_meal_plan
from mealsight.planning import PlanDaySpec
from tests.test_agent.test_meal_planner import FakeManager, _recipe, _standard_manager

TODAY = date(2026, 12, 14)
RECIPES = [(f"r{i:02d}", f"cuisine{i % 9}") for i in range(90)]  # more than any one pool holds


def _manager() -> FakeManager:
    manager = _standard_manager(RECIPES, missing={})

    def search(args: dict[str, Any]) -> ToolCallResult:
        # Like the real search: best first, cut to max_results.
        shown = RECIPES[: int(args["max_results"])]
        return ToolCallResult(
            success=True,
            data={"results": [_recipe(rid, c) for rid, c in shown], "total_matched": len(RECIPES)},
        )

    manager._responses[("recipe_engine", "search_recipes")] = search
    return manager


def _calls(manager: FakeManager, tool: str) -> list[dict[str, Any]]:
    return [args for _server, name, args in manager.calls if name == tool]


async def _plan(manager: FakeManager, exclude: list[str], specs: list[PlanDaySpec] | None = None) -> Any:
    days = len(specs) if specs else 7
    return await generate_meal_plan(
        days=days,
        servings=2,
        day_specs=specs,
        exclude_recipe_ids=exclude,
        today=TODAY,
        manager=manager,  # type: ignore[arg-type]
    )


async def test_without_exclusions_the_search_asks_for_the_usual_forty() -> None:
    manager = _manager()
    await _plan(manager, [])

    assert _calls(manager, "search_recipes")[0]["max_results"] == MAX_PLANNING_CANDIDATES


async def test_the_search_asks_for_forty_more_than_it_will_skip() -> None:
    manager = _manager()
    skipped = [rid for rid, _ in RECIPES[:25]]
    await _plan(manager, skipped)

    assert _calls(manager, "search_recipes")[0]["max_results"] == MAX_PLANNING_CANDIDATES + 25


async def test_an_excluded_recipe_is_never_matched_and_the_pool_is_still_forty_deep() -> None:
    manager = _manager()
    skipped = [rid for rid, _ in RECIPES[:25]]

    result = await _plan(manager, skipped)

    matched = {args["recipe_id"] for args in _calls(manager, "match_ingredients")}
    assert not matched & set(skipped)
    assert len(matched) == MAX_PLANNING_CANDIDATES  # ranks 26-65: the best forty that remain
    chosen = {d["recipe_id"] for d in result["days"]}
    assert chosen and not chosen & set(skipped)


async def test_the_pool_is_cut_to_forty_even_when_what_was_skipped_was_not_among_the_best() -> None:
    # The search was asked for 25 extra to make room for skipped recipes, but these were never in its results.
    manager = _manager()
    unseen = [f"not-in-results-{i}" for i in range(25)]

    await _plan(manager, unseen)

    assert len({a["recipe_id"] for a in _calls(manager, "match_ingredients")}) == MAX_PLANNING_CANDIDATES


async def test_a_week_still_fills_after_more_recipes_than_the_old_pool_held_are_excluded() -> None:
    # Fifty seen (more than a pool of forty could ever survive): a week is still planned from what is left.
    manager = _manager()
    skipped = [rid for rid, _ in RECIPES[:50]]

    result = await _plan(manager, skipped)

    assert result["plan_status"] == "complete"
    assert len([d for d in result["days"] if d["state"] == "planned"]) == 7


async def test_a_locked_day_does_not_take_a_pool_place_or_get_matched_twice() -> None:
    manager = _manager()
    specs = [PlanDaySpec(state="locked", recipe_id="r00", recipe_name="r00")] + [PlanDaySpec()] * 6

    await _plan(manager, [], specs)

    assert [a["recipe_id"] for a in _calls(manager, "match_ingredients")].count("r00") == 1
    assert _calls(manager, "search_recipes")[0]["max_results"] == MAX_PLANNING_CANDIDATES + 1
