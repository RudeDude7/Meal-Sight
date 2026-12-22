"""The meal planner's freshness bonus is the recommender's rule (pantry/freshness.py): food that has
expired earns nothing, sooner is worth more, more items are worth more with diminishing returns. Only the
weight and the day decay are the planner's own."""

from __future__ import annotations

import pytest

from mealsight.pantry import freshness
from mealsight.planning import scheduler
from mealsight.planning.models import PlanCandidate
from mealsight.planning.scheduler import build_schedule


def _candidate(recipe_id: str, expiring: dict[str, int] | None = None, cuisine: str = "c") -> PlanCandidate:
    expiring = expiring or {}
    return PlanCandidate(
        recipe_id=recipe_id,
        name=recipe_id,
        cuisine=cuisine,
        meal_type="main",
        cook_time_minutes=30,
        match_score=0.5,
        can_cook=True,
        critical_missing=[],
        missing_ingredient_names=[],
        all_ingredient_names=[],
        protein_type=None,
        uses_expiring_ingredient_names=list(expiring),
        cuisine_score=0.5,
        repetition_score=0.0,
        repetition_recommendation=None,
        expiring_days_remaining=expiring,
    )


def _bonus(expiring: dict[str, int], day: int = 0, days: int = 5) -> float:
    candidate = _candidate("x", expiring)
    usable = scheduler._usable_expiring(candidate, set(expiring), day)
    return scheduler._decayed_freshness_bonus(candidate, usable, day, days)


def test_food_that_has_expired_earns_the_planner_nothing() -> None:
    assert _bonus({"milk": -1}) == 0.0
    assert _bonus({"milk": -2, "cream": -1}) == 0.0
    assert _bonus({"milk": 1, "cream": -1}) == _bonus({"milk": 1})


def test_a_recipe_using_only_expired_food_is_not_chosen_for_it() -> None:
    plain, expired, fresh = (
        _candidate("a-plain"),
        _candidate("z-expired", {"milk": -1}),
        _candidate("z-fresh", {"milk": 1}),
    )

    # Equal otherwise, ties break on recipe id, so only a real bonus can lift a "z" recipe over "a-plain".
    assert (
        build_schedule([plain, expired], days=1, max_same_protein_per_week=9).days[0].recipe_id == "a-plain"
    )
    assert build_schedule([plain, fresh], days=1, max_same_protein_per_week=9).days[0].recipe_id == "z-fresh"


def test_sooner_is_worth_more_than_later() -> None:
    assert _bonus({"a": 1}) > _bonus({"a": 2}) > _bonus({"a": 3}) > 0


def test_more_items_earn_more_with_diminishing_returns_and_never_triple() -> None:
    one, two, three = (_bonus({f"i{n}": 1 for n in range(count)}) for count in (1, 2, 3))

    assert one < two < three
    assert three < 3 * one
    assert (two - one) > (three - two)


def test_the_planners_bonus_is_the_shared_rule_with_its_own_weight_and_the_day_decay() -> None:
    items = {"a": 2, "b": 3}  # both still good on day 2, so both count there
    expected = freshness.freshness_bonus(
        [{"urgency": freshness.urgency(d)} for d in items.values()],
        weight=scheduler.FRESHNESS_BONUS_WEIGHT,
    )

    assert _bonus(items, day=0) == pytest.approx(expected)
    assert _bonus(items, day=2, days=5) == pytest.approx(expected * (1 - 2 / 5))
    # An item that will have expired by that day is no longer counted.
    assert _bonus({"a": 1}, day=2) == 0.0


def test_the_weight_is_the_planners_own_constant_and_does_not_fork_the_logic(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    base = _bonus({"a": 1, "b": 2})

    monkeypatch.setattr(scheduler, "FRESHNESS_BONUS_WEIGHT", 2 * scheduler.FRESHNESS_BONUS_WEIGHT)

    assert _bonus({"a": 1, "b": 2}) == pytest.approx(2 * base)
    assert freshness.FRESHNESS_BONUS_WEIGHT == 0.15  # the recommender's ceiling is not the planner's to move


def test_the_ceiling_is_the_planners_weight() -> None:
    assert _bonus({f"i{n}": 1 for n in range(40)}) <= scheduler.FRESHNESS_BONUS_WEIGHT
