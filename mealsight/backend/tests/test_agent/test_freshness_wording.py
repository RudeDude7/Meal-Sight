"""The freshness dimension says three different things for three different situations."""

from __future__ import annotations

from mealsight.agent.reasoning_facts import (
    freshness_dimension,
    nutrition_dimension,
    taste_dimension,
    variety_dimension,
)

RECIPE = {"matched_items": [{"name": "potato"}, {"name": "onion"}]}


def test_nothing_expiring_says_so_and_does_not_claim_freshness_was_skipped() -> None:
    result = freshness_dimension(RECIPE, {}, {})
    assert result["applies"] is False
    text = result["reasoning"]
    assert "Nothing in your pantry is close to expiring" in text
    assert "did not influence" in text
    assert "not a factor" not in text and "Uses none" not in text


def test_expiring_items_the_recipe_ignores_are_a_named_tradeoff() -> None:
    result = freshness_dimension(RECIPE, {"chicken": 1, "milk": 0}, {})
    assert result["applies"] is True
    text = result["reasoning"]
    assert text.startswith("Tradeoff:")
    assert "milk (expires today), chicken (expires in 1 day(s))" in text, "soonest first"
    assert text.endswith("This recipe uses none of them.")
    single = freshness_dimension(RECIPE, {"spaghetti": 1}, {})["reasoning"]
    assert single == (
        "Tradeoff: close to expiring in your pantry: spaghetti (expires in 1 day(s)). "
        "This recipe does not use it."
    )


def test_a_recipe_that_uses_an_expiring_item_is_unchanged() -> None:
    result = freshness_dimension(RECIPE, {"potato": 2, "chicken": 1}, {})
    assert result["applies"] is True
    assert "Uses 1 pantry item(s)" in result["reasoning"] and "potato" in result["reasoning"]
    assert "Tradeoff" not in result["reasoning"]


def test_a_stale_matched_item_is_still_flagged_when_nothing_else_is_expiring() -> None:
    result = freshness_dimension(RECIPE, {}, {"onion": -4})
    assert result["applies"] is True
    assert "Check before cooking" in result["reasoning"]


def test_other_not_applicable_states_say_what_the_absence_means() -> None:
    assert "could not influence" in nutrition_dimension({})["reasoning"]
    assert "repetition" in variety_dimension({}, [])["reasoning"]
    assert "not personalised" in taste_dimension({}, {})["reasoning"]
