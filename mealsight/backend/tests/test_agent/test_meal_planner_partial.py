"""Partial plans, variety across plans, and skip-day evidence, through generate_meal_plan (FakeManager)."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest

from mealsight.agent.mcp_client import ToolCallResult
from mealsight.agent.meal_planner import generate_meal_plan
from mealsight.planning import PlanConstraintsUnsatisfiable, PlanDaySpec
from tests.test_agent.test_meal_planner import FakeManager, _standard_manager

TODAY = date(2026, 12, 14)  # a Monday


def _manager(count: int, **kwargs: Any) -> FakeManager:
    return _standard_manager([(f"r{i}", f"cuisine{i}") for i in range(count)], **kwargs)


def _history(manager: FakeManager, meals: list[dict[str, Any]]) -> None:
    manager._responses[("user_intelligence", "get_meal_history")] = ToolCallResult(
        success=True, data={"meals": meals, "count": len(meals)}
    )


async def _plan(manager: FakeManager, **kwargs: Any) -> dict[str, Any]:
    args: dict[str, Any] = {"days": 5, "servings": 2, "today": TODAY, "manager": manager}
    return await generate_meal_plan(**{**args, **kwargs})


async def test_a_pool_too_small_gives_the_days_it_can_and_says_so() -> None:
    result = await _plan(_manager(3, missing={}), allow_partial=True)

    assert result["plan_status"] == "partial"
    assert [d["state"] for d in result["days"]] == ["planned"] * 3 + ["unfilled"] * 2
    assert [u["date"] for u in result["unfilled_days"]] == ["2026-12-17", "2026-12-18"]


async def test_without_allow_partial_the_same_request_is_still_refused() -> None:
    with pytest.raises(PlanConstraintsUnsatisfiable):
        await _plan(_manager(3, missing={}))


async def test_a_full_plan_is_complete_with_nothing_unfilled() -> None:
    result = await _plan(_manager(6, missing={}), allow_partial=True)
    assert result["plan_status"] == "complete" and result["unfilled_days"] == []


async def test_relaxations_are_found_by_trying_them_not_guessed() -> None:
    manager = _manager(6, missing={})
    full = manager._responses[("recipe_engine", "search_recipes")]
    assert callable(full)

    def search(args: dict[str, Any]) -> ToolCallResult:
        # Under a time limit only 2 recipes qualify; without one there are 6.
        result = full(args)
        if args.get("max_cook_time"):
            result.data["results"] = result.data["results"][:2]  # type: ignore[index]
        return result

    manager._responses[("recipe_engine", "search_recipes")] = search

    result = await _plan(manager, allow_partial=True, max_cook_time_minutes=20)

    assert result["plan_status"] == "partial"
    assert result["relaxations"] == [
        {
            "change": "Allow recipes of any cooking time",
            "kind": "max_cook_time",
            "value": None,
            "fills_days": 5,
            "of_days": 5,
        }
    ]


async def test_nothing_plannable_is_refused_with_the_relaxations_that_would_give_a_plan() -> None:
    manager = _manager(6, missing={})
    full = manager._responses[("recipe_engine", "search_recipes")]
    assert callable(full)

    def search(args: dict[str, Any]) -> ToolCallResult:
        if args.get("max_cook_time"):
            return ToolCallResult(success=True, data={"results": [], "total_matched": 0})
        return full(args)

    manager._responses[("recipe_engine", "search_recipes")] = search

    with pytest.raises(PlanConstraintsUnsatisfiable) as caught:
        await _plan(manager, allow_partial=True, max_cook_time_minutes=1)
    assert [s["kind"] for s in caught.value.suggestions] == ["max_cook_time"]


async def test_a_request_no_single_change_can_fill_is_refused_with_no_suggestions() -> None:
    manager = _manager(6, missing={})
    manager._responses[("recipe_engine", "search_recipes")] = ToolCallResult(
        success=True, data={"results": [], "total_matched": 0}
    )

    with pytest.raises(PlanConstraintsUnsatisfiable) as caught:
        await _plan(manager, allow_partial=True, max_cook_time_minutes=10, dietary_restrictions=["vegan"])
    assert caught.value.suggestions == []


async def test_readiness_counts_the_days_that_can_be_cooked_now() -> None:
    manager = _manager(5, missing={"r1": ["saffron"], "r3": ["saffron", "mace"]})
    result = await _plan(manager, allow_partial=True)

    readiness = result["readiness"]
    assert readiness["planned_days"] == 5 and readiness["cookable_days"] == 3
    assert len(readiness["needs_shopping_days"]) == 2
    assert len(result["readiness_context"]["recipe_ids"]) == 2


async def test_a_dish_cooked_yesterday_is_passed_over_when_the_alternatives_fit_as_well() -> None:
    manager = _manager(6, missing={})
    _history(manager, [{"recipe_id": "r0", "date": (TODAY - timedelta(days=1)).isoformat()}])

    result = await _plan(manager, days=5)

    assert "r0" not in {d["recipe_id"] for d in result["days"] if d["state"] == "planned"}


async def test_a_dish_seen_recently_is_still_chosen_when_nothing_else_is_left_and_says_why() -> None:
    manager = _manager(3, missing={})
    _history(manager, [{"recipe_id": "r0", "date": (TODAY - timedelta(days=2)).isoformat()}])

    result = await _plan(manager, days=3)

    seen = next(d for d in result["days"] if d["recipe_id"] == "r0")
    assert seen["seen_note"] == "You cooked this 2 days ago."


async def test_a_plan_the_user_was_shown_counts_as_seen() -> None:
    manager = _manager(6, missing={})
    shown = {"r0": TODAY, "r1": TODAY}
    result = await _plan(manager, days=4, recently_planned=shown)
    assert {"r0", "r1"}.isdisjoint({d["recipe_id"] for d in result["days"]})


async def test_a_liked_dish_returns_even_though_it_was_just_cooked() -> None:
    manager = _manager(6, missing={})
    manager._responses[("user_intelligence", "get_user_profile")] = ToolCallResult(
        success=True, data={"cuisine_preferences": {}, "recipe_ratings": {"r0": 1.0}}
    )
    _history(manager, [{"recipe_id": "r0", "date": (TODAY - timedelta(days=1)).isoformat()}])

    result = await _plan(manager, days=3)

    assert "r0" in {d["recipe_id"] for d in result["days"]}


def _weeks_of_meals(never: set[int]) -> list[dict[str, Any]]:
    days = [TODAY - timedelta(days=n) for n in range(1, 56)]
    return [{"recipe_id": None, "date": d.isoformat()} for d in days if d.weekday() not in never]


async def test_skip_is_offered_for_a_weekday_never_cooked_when_there_is_enough_history() -> None:
    manager = _manager(8, missing={})
    _history(manager, _weeks_of_meals({1}))

    result = await _plan(manager, days=7)

    assert result["skip_days"]["enough_history"] and result["skip_days"]["never_cooked"] == ["Tuesday"]
    offered = [d["date"] for d in result["days"] if d.get("skip_suggested")]
    assert offered == ["2026-12-15"]  # the Tuesday
    assert all(d["state"] == "planned" for d in result["days"])  # offered, not imposed


async def test_a_locked_day_is_never_offered_a_skip() -> None:
    manager = _manager(8, missing={})
    _history(manager, _weeks_of_meals({1}))
    specs = [PlanDaySpec(state="open")] * 7
    specs[1] = PlanDaySpec(state="locked", recipe_id="r2", recipe_name="r2")

    result = await _plan(manager, days=7, day_specs=specs)

    assert not any(d.get("skip_suggested") for d in result["days"])


async def test_without_enough_history_nothing_is_offered_and_the_evidence_is_reported() -> None:
    manager = _manager(8, missing={})
    _history(manager, _weeks_of_meals({1})[:6])

    result = await _plan(manager, days=7)

    skip = result["skip_days"]
    assert not skip["enough_history"] and skip["never_cooked"] == []
    assert skip["meals_logged"] == 6 and skip["min_meals"] == 20
    assert not any(d.get("skip_suggested") for d in result["days"])
