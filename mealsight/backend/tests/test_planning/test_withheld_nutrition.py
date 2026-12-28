"""A recipe whose nutrition figure is withheld (too little measurable) must never be read as a number, a
"not high protein", or a day of "partial" data, by anything downstream of calculate_nutrition."""

from __future__ import annotations

import importlib
from typing import Any

from mealsight.agent.nodes.generate_output import _format_available_response
from mealsight.agent.reasoning_facts import nutrition_dimension, protein_met
from mealsight.planning.week_nutrition import EatingDay, summarize_week

reason_module = importlib.import_module("mealsight.agent.nodes.reason")

NOTE = (
    "No nutrition figure for this recipe: the recipe gives chicken legs, onions and carrots as counts or "
    "measures rather than weights, and a total without its main ingredients would not describe the dish. "
    "This is about the recipe's data, not your pantry."
)


def withheld(note: str = NOTE) -> dict[str, Any]:
    return {
        "recipe_id": "1",
        "servings": 1,
        "calories": None,
        "protein_g": None,
        "carbs_g": None,
        "fat_g": None,
        "fiber_g": None,
        "sodium_mg": None,
        "withheld": True,
        "unmeasured_ingredients": ["Chicken Legs", "Onions", "Carrots"],
        "ingredients_covered": 3,
        "ingredients_total": 13,
        "coverage_pct": 23.1,
        "tags": [],
        "coverage_note": note,
    }


def full(calories: float) -> dict[str, Any]:
    return {
        "calories": calories,
        "protein_g": 10.0,
        "carbs_g": 20.0,
        "fat_g": 5.0,
        "fiber_g": 2.0,
        "sodium_mg": 300.0,
        "ingredients_covered": 10,
        "ingredients_total": 10,
    }


def test_the_model_prompt_says_the_figure_is_not_available_and_never_shows_a_number() -> None:
    text = reason_module._format_nutrition(withheld())
    assert text.startswith("nutrition: NOT AVAILABLE for this recipe, do not estimate it.")
    assert (
        "the recipe gives chicken legs, onions and carrots as counts or measures rather than weights" in text
    )
    assert "None" not in text and "kcal" not in text


def test_the_reasoning_panel_gets_the_reason_not_a_row_of_nones() -> None:
    fact = nutrition_dimension({"nutrition_info": withheld()})
    assert fact["applies"] is False
    assert "the recipe gives chicken legs, onions and carrots as counts" in fact["reasoning"]
    assert "not your pantry" in fact["reasoning"]
    assert "None" not in fact["reasoning"]


def test_a_withheld_recipe_is_not_called_not_high_protein() -> None:
    assert protein_met("high-protein", {"nutrition_info": withheld()}) is None


def test_the_text_answer_gives_the_reason_instead_of_figures() -> None:
    text = _format_available_response(
        detail={"name": "Rosol"},
        scaled=None,
        nutrition_info=withheld(),
        matched_entry=None,
        substitutions=[],
        grocery_list=None,
        top_recommendation={},
        target_servings=2,
    )
    assert NOTE in text
    assert "None" not in text and "Nutrition (per serving)" not in text


def _day(i: int, data: dict[str, Any] | None, name: str = "Dish") -> EatingDay:
    return EatingDay(f"2026-12-{14 + i}", f"{name} {i}", False, data)


def test_a_withheld_day_adds_nothing_and_counts_as_no_figure_not_as_partial_coverage() -> None:
    """23% coverage is on the withheld result, but no figure came with it: the day must score as none."""
    week = summarize_week([_day(0, full(500)), _day(1, withheld(), "Rosol"), _day(2, full(700))])
    assert week["total_calories"] == 1200
    assert week["no_data_days"] == 1 and week["partial_days"] == 0 and week["no_figure_days"] == 1
    assert week["days"][1]["coverage_pct"] is None
    assert week["days"][1]["withheld_reason"] == NOTE
    assert week["days"][0]["withheld_reason"] is None
    assert "Left out, no figure for 1 day: Rosol 1 (" in week["coverage_note"]
    assert "chicken legs, onions and carrots" in week["coverage_note"]
    assert "couldn't be measured" not in week["coverage_note"]
    assert week["confidence"] == "partial"
    assert week["coverage_note"].startswith("At least these amounts, across the 2 of 3 eating days")


def test_a_week_where_most_days_have_no_figure_offers_no_weekly_total_and_names_them() -> None:
    days = [_day(0, full(500)), *[_day(i, withheld(), f"Soup {i}") for i in range(1, 5)]]
    week = summarize_week(days)
    assert week["confidence"] == "partial"
    assert week["total_calories"] == 500  # the one measurable day, as a floor
    assert week["average_per_complete_day"] == {
        "calories": 500.0,
        "protein_g": 10.0,
        "carbs_g": 20.0,
        "fat_g": 5.0,
        "fiber_g": 2.0,
        "sodium_mg": 300.0,
    }
    assert week["no_figure_days"] == 4
    assert week["coverage_note"].startswith(
        "At least these amounts, across the 1 of 5 eating days we could measure."
    )
    assert "Left out, no figure for 4 days" in week["coverage_note"]
    assert "%" not in week["coverage_note"]


def test_a_week_of_nothing_but_withheld_days_has_no_average_at_all() -> None:
    week = summarize_week([_day(i, withheld()) for i in range(3)])
    assert week["confidence"] == "poor" and week["average_per_complete_day"] is None
    assert week["no_data_days"] == 3 and week["total_calories"] == 0


def partial() -> dict[str, Any]:
    return {
        "recipe_id": "2",
        "servings": 2,
        "calories": 472.0,
        "protein_g": 20.0,
        "carbs_g": 30.0,
        "fat_g": 25.0,
        "fiber_g": 2.0,
        "sodium_mg": 800.0,
        "withheld": False,
        "lower_bound": True,
        "unmeasured_ingredients": ["Bread", "Cheddar Cheese", "Colby Jack Cheese"],
        "ingredients_covered": 11,
        "ingredients_total": 14,
        "coverage_pct": 78.6,
        "tags": [],
        "coverage_note": (
            "Nutrition calculated from 11 of 14 ingredients (79% coverage); the recipe gives bread, cheddar "
            "cheese and colby jack cheese as counts or measures rather than weights, so these figures are "
            "lower bounds and the real values are higher."
        ),
    }


def test_the_model_is_told_a_partial_figure_is_a_floor_and_not_to_call_the_dish_light() -> None:
    text = reason_module._format_nutrition(partial())
    assert "calories at least 472.0 kcal" in text and "protein at least 20.0 g" in text
    assert "THESE ARE LOWER BOUNDS" in text
    assert "Do not call this recipe light, low-calorie or low in anything" in text


def test_a_full_coverage_figure_reads_plain_to_the_model() -> None:
    complete = {**partial(), "lower_bound": False, "ingredients_covered": 14, "coverage_pct": 100.0}
    text = reason_module._format_nutrition(complete)
    assert "at least" not in text and "LOWER BOUNDS" not in text
    assert "calories 472.0 kcal" in text


def test_a_result_with_no_flag_falls_back_to_its_coverage() -> None:
    old = {k: v for k, v in partial().items() if k != "lower_bound"}
    assert "LOWER BOUNDS" in reason_module._format_nutrition(old)


def test_the_reasoning_panel_and_text_answer_say_at_least_for_a_partial_recipe() -> None:
    fact = nutrition_dimension({"nutrition_info": partial()})
    assert "at least 472.0 kcal" in fact["reasoning"] and "lower bounds" in fact["reasoning"]
    text = _format_available_response(
        detail={"name": "Grilled Mac and Cheese Sandwich"},
        scaled=None,
        nutrition_info=partial(),
        matched_entry=None,
        substitutions=[],
        grocery_list=None,
        top_recommendation={},
        target_servings=2,
    )
    assert "Nutrition (per serving): at least 472.0 cal, at least 20.0g protein" in text
    assert "lower bounds" in text
