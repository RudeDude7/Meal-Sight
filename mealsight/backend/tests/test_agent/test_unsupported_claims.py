"""The page may say only what the data backs: no factory default as the user's habit, no machine
vocabulary, no "cookable" over missing important items, no wrong cause,
no scaled estimate passed off as meeting a limit."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from mealsight.agent.nodes.reason import _no_cookable_explanation
from mealsight.agent.reasoning_facts import (
    context_dimension,
    cook_time_fact,
    ingredient_match_dimension,
    protein_shortfall_note,
    variety_dimension,
)
from mealsight.perception.fusion import merge_perceptions
from mealsight.perception.models import TextPerception
from mealsight.user_intelligence.client_profile import ClientProfile, apply_client_profile
from mealsight.user_intelligence.models import UserProfile


def _profile(stored: list[str] | None = None) -> UserProfile:
    return UserProfile(
        dietary_restrictions=[],
        disliked_ingredients=[],
        preferred_cook_time_minutes=30,
        household_size=1,
        protein_preference=None,
        cooking_skill="intermediate",
        budget_sensitivity="moderate",
        cuisine_preferences={},
        cuisine_preference_data_points={},
        stored_fields=stored or [],
    )


def _text() -> TextPerception:
    return TextPerception(
        servings=None,
        max_cook_time_minutes=None,
        dietary_restrictions=[],
        cuisine_preference=None,
        avoid_ingredients=[],
        avoid_dishes=[],
        mood_or_preference=None,
        protein_preference=None,
        occasion=None,
        additional_context=None,
    )


def _context(profile: UserProfile) -> str:
    unified = merge_perceptions(None, None, _text(), user_profile=profile)
    recipe = {"cook_time_minutes": 20, "servings_base": 1, "cuisine": "Greek"}
    return context_dimension(recipe, unified, {})["reasoning"]


def test_a_factory_default_is_not_called_the_users_habit() -> None:
    text = _context(_profile())
    assert "usual" not in text and "saved" not in text.split("Sized")[0]
    assert text.startswith("Takes 20 min.")
    assert "no household size is saved and none was stated" in text


def test_a_saved_value_is_called_saved() -> None:
    text = _context(_profile(["preferred_cook_time_minutes", "household_size"]))
    assert "within your saved preference of about 30 minutes" in text
    assert "your saved household size" in text


def test_a_browser_value_counts_as_set() -> None:
    merged = apply_client_profile(_profile(), ClientProfile(household_size=3))
    assert "household_size" in merged.stored_fields
    assert "preferred_cook_time_minutes" not in merged.stored_fields


def test_repetition_is_in_words_with_the_window_the_rule_used() -> None:
    recipe = {
        "repetition_recommendation": "suggest_alternative",
        "repetition_score": 0.5,
        "repetition_reason": "British cuisine already makes up 1 of 2 cuisine-known meals "
        "in the last 7 days.",
    }
    today = date.today()
    history = [
        {"recipe_name": "Pie", "date": str(today - timedelta(days=2))},
        {"recipe_name": "Stew", "date": str(today - timedelta(days=10))},
    ]
    text = variety_dimension(recipe, history)["reasoning"]
    assert "suggest_alternative" not in text and "score" not in text
    assert "Meals in the last 7 days, the window the repetition check uses: Pie." in text
    assert "Earlier on record, not counted by that check: Stew." in text
    assert "a different recipe would add more variety" in text and "1 of 2" in text


def _missing(*items: tuple[str, str]) -> list[dict[str, Any]]:
    return [{"name": n, "importance": i} for n, i in items]


def test_cookable_with_important_items_missing_says_so() -> None:
    recipe = {
        "can_cook": True,
        "match_score": 0.55,
        "matched_items": [{"name": "bun"}],
        "missing_items": _missing(("sauce", "important"), ("pickles", "important"), ("sesame", "optional")),
        "substitutable_items": [{"original": "beef", "substitute": "mushrooms"}],
    }
    text = ingredient_match_dimension(recipe)["reasoning"]
    assert "can be cooked with what you have" not in text
    assert "only apart from 2 important items you do not have (sauce, pickles)" in text
    assert "substitutions above" in text


def test_missing_only_optional_items_keeps_the_plain_claim() -> None:
    recipe = {
        "can_cook": True,
        "match_score": 0.9,
        "matched_items": [{"name": "rice"}],
        "missing_items": _missing(("parsley", "optional")),
    }
    assert "it can be cooked with what you have" in ingredient_match_dimension(recipe)["reasoning"]


def test_substitution_only_is_cookable_with_substitutions() -> None:
    recipe = {
        "can_cook": True,
        "match_score": 0.9,
        "matched_items": [{"name": "rice"}],
        "missing_items": [],
        "substitutable_items": [{"original": "cream", "substitute": "yogurt"}],
    }
    assert "can be cooked with the substitutions above" in ingredient_match_dimension(recipe)["reasoning"]


def test_a_forbidden_protein_is_not_blamed_on_the_pantry() -> None:
    note = protein_shortfall_note("shrimp", [{"name": "x"}], [], ["shellfish-free"])
    assert "shellfish-free restriction rules out shrimp" in note and "pantry" not in note
    plain = protein_shortfall_note("shrimp", [{"name": "x"}], [], [])
    assert "Your pantry has no shrimp" in plain


class _U:
    stated_max_cook_time_minutes = None
    cuisine_preference = None


def test_advice_names_only_constraints_the_user_set() -> None:
    closest = [{"name": "Stew", "missing_items": [{"name": "leek"}]}]
    assert "relax" not in _no_cookable_explanation(closest, _U())["explanation"]

    class _Set(_U):
        stated_max_cook_time_minutes = 15
        cuisine_preference = "Peruvian"

    text = _no_cookable_explanation(closest, _Set())["explanation"]
    assert "relax your cook-time limit or cuisine preference" in text


def test_a_scaled_estimate_is_said_to_be_one_and_the_limit_is_judged_on_the_written_time() -> None:
    text = cook_time_fact(13, 15, as_written=19, relaxed_to=None)
    assert "estimate" in text and "19 min as written" in text
    # 19 min as written does not meet a 15 minute limit, and no relaxation is recorded: not "within".
    assert "within" not in text and "EXCEEDS" in text


def test_a_relaxed_limit_is_reported_as_relaxed() -> None:
    text = cook_time_fact(13, 15, as_written=19, relaxed_to=22)
    assert "could not be met" in text and "raised it to 22" in text and "not a 15-minute meal" in text
    assert "within your 15-minute limit" not in text


def test_a_limit_that_held_is_still_said_plainly() -> None:
    assert (
        cook_time_fact(20, 30, as_written=20)
        == "Takes 20 min, and 20 min as written is within your 30-minute limit."
    )


async def test_a_dish_with_a_qualifier_is_found_in_the_collection_and_a_cuisine_word_is_not_a_dish() -> None:
    from mealsight.agent.request_audit import _tokens

    assert _tokens("A classic New York cheesecake") == ["new", "york", "cheesecake"]
    assert _tokens("Tunisian dinner", frozenset({"tunisian"})) == []
