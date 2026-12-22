"""The freshness bonus scales with how soon and how many expiring items a recipe uses, and food that has
gone off earns nothing; the reasoning that explains the ranking reads the same list, so it cannot claim a
credit that was not given."""

from __future__ import annotations

import pytest

from mealsight.agent.nodes.match_rank import INGREDIENT_MATCH_WEIGHT, match_rank
from mealsight.agent.reasoning_facts import expiring_used_by, freshness_dimension
from mealsight.agent.state import MealSightState
from mealsight.config.settings import settings
from mealsight.pantry.freshness import (
    FRESHNESS_BONUS_WEIGHT,
    expiring_uses,
    freshness_bonus,
    urgency,
)
from tests.test_agent.test_nodes import RecordingRank, _fake_runtime, _match_data, _recipe, _unified


def _bonus(*days: int) -> float:
    return freshness_bonus(
        [{"name": f"i{n}", "days_remaining": d, "urgency": urgency(d)} for n, d in enumerate(days)]
    )


def test_the_ceiling_is_the_old_flat_bonus_and_stays_well_under_ingredient_match() -> None:
    assert FRESHNESS_BONUS_WEIGHT == 0.15
    assert FRESHNESS_BONUS_WEIGHT < INGREDIENT_MATCH_WEIGHT
    assert _bonus(*([1] * 50)) <= FRESHNESS_BONUS_WEIGHT
    assert _bonus(*([1] * 10)) == pytest.approx(FRESHNESS_BONUS_WEIGHT, abs=1e-3)


def test_food_that_has_expired_contributes_nothing() -> None:
    assert urgency(-1) == 0.0
    assert _bonus(-1) == 0.0
    assert _bonus(-2, -2, -2) == 0.0
    assert _bonus(1, 1, -1) == _bonus(1, 1)


def test_urgency_peaks_at_today_or_tomorrow_and_falls_across_the_window() -> None:
    window = settings.expiring_soon_days
    assert urgency(0) == urgency(1) == 1.0
    values = [urgency(d) for d in range(1, window + 1)]
    assert values == sorted(values, reverse=True)
    assert len(set(values)) == len(values)
    assert all(0 < v <= 1 for v in values)
    assert urgency(window + 1) == 0.0


def test_sooner_expiry_earns_more_than_later() -> None:
    assert _bonus(1) > _bonus(2) > _bonus(3) > 0


def test_the_window_is_the_systems_own_setting() -> None:
    assert urgency(settings.expiring_soon_days) > 0
    assert urgency(settings.expiring_soon_days + 1) == 0
    assert urgency(6, window_days=7) > 0  # a wider window is honoured, there is no second constant


def test_more_items_earn_more_with_diminishing_returns_and_never_triple() -> None:
    one, two, three, four = (_bonus(*([1] * n)) for n in (1, 2, 3, 4))
    assert one < two < three < four <= FRESHNESS_BONUS_WEIGHT
    assert three < 3 * one
    assert (two - one) > (three - two) > (four - three)


def test_an_item_with_no_days_on_record_still_earns_something_but_less_than_urgent() -> None:
    assert 0 < freshness_bonus([{"name": "x", "days_remaining": None, "urgency": urgency(None)}]) < _bonus(1)


def test_uses_are_counted_once_per_pantry_item_and_match_by_canonical_name_and_specificity() -> None:
    matched = [{"name": "chicken"}, {"name": "tomato"}, {"name": "tomato"}]
    expiring = [
        {"name": "chicken thigh", "days_remaining": 1},
        {"name": "Tomatoes", "days_remaining": 2},
        {"name": "sweet potato", "days_remaining": 1},
    ]

    uses = expiring_uses(matched, expiring)

    assert [(u["name"], u["recipe_line"]) for u in uses] == [
        ("chicken thigh", "chicken"),
        ("Tomatoes", "tomato"),
    ]


def test_an_expired_item_the_recipe_uses_is_listed_with_no_credit() -> None:
    uses = expiring_uses([{"name": "avocado"}], [{"name": "avocado", "days_remaining": -1}])

    assert [(u["name"], u["urgency"]) for u in uses] == [("avocado", 0.0)]
    assert freshness_bonus(uses) == 0.0


async def _ranked(expiring: list[dict[str, object]], matched: list[dict[str, str]]) -> dict[str, object]:
    mcp = RecordingRank({"r": _match_data(0.5, matched_items=matched)})
    state: MealSightState = {
        "recipe_candidates": [_recipe("r")],
        "unified_request": _unified(),
        "expiring_items": expiring,  # type: ignore[typeddict-item]
        "stream_messages": [],
    }
    return (await match_rank(state, _fake_runtime(mcp)))["matched_recipes"][0]  # type: ignore[no-any-return]


async def test_a_recipe_using_only_expired_food_gets_no_flag_and_no_bonus() -> None:
    entry = await _ranked([{"name": "avocado", "days_remaining": -1}], [{"name": "avocado"}])
    fresh = await _ranked([{"name": "avocado", "days_remaining": 1}], [{"name": "avocado"}])

    assert entry["uses_expiring_ingredient"] is False
    assert entry["freshness_bonus"] == 0.0
    assert fresh["uses_expiring_ingredient"] is True
    assert fresh["composite_score"] - entry["composite_score"] == pytest.approx(  # type: ignore[operator]
        fresh["freshness_bonus"]  # type: ignore[arg-type]
    )


async def test_three_items_going_tomorrow_outrank_one_going_later_and_the_flag_matches_the_credit() -> None:
    many = await _ranked(
        [{"name": n, "days_remaining": 1} for n in ("a", "b", "c")],
        [{"name": "a"}, {"name": "b"}, {"name": "c"}],
    )
    late = await _ranked([{"name": "a", "days_remaining": 3}], [{"name": "a"}])

    assert many["freshness_bonus"] > late["freshness_bonus"] > 0  # type: ignore[operator]
    for entry in (many, late):
        assert bool(expiring_used_by(entry, {})) is entry["uses_expiring_ingredient"]


async def test_the_reasoning_never_claims_freshness_for_a_recipe_that_earned_none() -> None:
    expired = await _ranked([{"name": "avocado", "days_remaining": -1}], [{"name": "avocado"}])
    expiring_by_name = {"avocado": -1}

    text = freshness_dimension(expired, expiring_by_name, {})["reasoning"]

    assert expiring_used_by(expired, expiring_by_name) == []
    assert "Uses 1 pantry item" not in text
    assert "earns no freshness credit" in text
    assert "avocado (expired 1 day(s) ago)" in text


async def test_the_reasoning_credits_exactly_the_items_that_were_credited() -> None:
    entry = await _ranked(
        [{"name": "basil", "days_remaining": 1}, {"name": "avocado", "days_remaining": -1}],
        [{"name": "basil"}, {"name": "avocado"}],
    )

    used = expiring_used_by(entry, {"basil": 1, "avocado": -1})
    text = freshness_dimension(entry, {"basil": 1, "avocado": -1}, {})["reasoning"]

    assert used == ["basil (expires in 1 day(s))"]
    assert "Uses 1 pantry item(s)" in text
    assert "avocado (expired 1 day(s) ago)" in text and "earns no freshness credit" in text
