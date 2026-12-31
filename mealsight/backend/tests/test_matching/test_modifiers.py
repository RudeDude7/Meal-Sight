"""Which words describe the pack or the preparation (stripped from the match key) and which change the food
(kept). The test for each word: could someone holding the plain item cook the recipe? Butter for "unsalted
butter": yes. Apricots for "dried apricots": no. KNOWN_ISSUES 31."""

from __future__ import annotations

import pytest

from mealsight.matching.matcher import RecipeIngredientInput, match_recipe
from mealsight.matching.normalize import normalize_ingredient, nutrition_key
from mealsight.matching.specificity import compare_specificity
from mealsight.pantry.freshness import expiring_uses
from mealsight.seed.load_nutrition import load_nutrition_entries


@pytest.mark.parametrize(
    ("typed", "plain"),
    [
        ("Unsalted Butter", "butter"),
        ("Salted Butter", "butter"),
        ("Semi-skimmed Milk", "milk"),
        ("Whole Milk", "milk"),
        ("Skimmed milk", "milk"),
        ("Full-fat Greek yogurt", "greek yogurt"),
        ("Free-range eggs", "egg"),
        ("Extra virgin olive oil", "olive oil"),
        ("Charlotte potatoes", "potato"),
        ("Floury Potatoes", "potato"),
        ("Maris Piper potatoes", "potato"),
        ("Frozen Peas", "peas"),
        ("Dried Oregano", "oregano"),
        ("Ground Cumin", "cumin"),
        ("Plain Flour", "flour"),
        ("Minced Beef", "beef"),
    ],
)
def test_a_word_that_does_not_change_the_food_is_stripped(typed: str, plain: str) -> None:
    assert normalize_ingredient(typed) == plain


@pytest.mark.parametrize(
    ("typed", "plain"),
    [
        ("Dried Apricots", "apricot"),
        ("Dried Fruit", "fruit"),
        ("Sun-Dried Tomatoes", "tomato"),
        ("Frozen Yogurt", "yogurt"),
        ("Ground Almonds", "almond"),
        ("Ground Ginger", "ginger"),
        ("Plain Chocolate", "chocolate"),
        ("Whole Wheat", "wheat"),
        ("Hot Chocolate", "chocolate"),
        ("Salted Cod", "cod"),
        ("Smoked Salmon", "salmon"),
        ("Semi-sweet chocolate", "chocolate"),
    ],
)
def test_a_word_that_changes_the_food_is_kept(typed: str, plain: str) -> None:
    key = normalize_ingredient(typed)
    assert key != plain and plain in key


def _line(name: str, importance: str = "critical") -> RecipeIngredientInput:
    return RecipeIngredientInput(name=name, importance=importance)  # type: ignore[arg-type]


def test_dried_apricots_are_not_matched_by_fresh_apricots() -> None:
    result = match_recipe([_line("Dried Apricots")], ["apricot"], {}, {})
    assert [m.name for m in result.missing_items] == ["dried apricot"] and not result.can_cook


def test_frozen_yogurt_is_not_matched_by_yogurt_nor_the_reverse() -> None:
    assert not match_recipe([_line("Frozen Yogurt")], ["yogurt"], {}, {}).can_cook
    assert not match_recipe([_line("Yogurt")], ["frozen yogurt"], {}, {}).can_cook


def test_unsalted_butter_is_matched_by_butter_and_floury_potatoes_by_potato() -> None:
    assert match_recipe([_line("Unsalted Butter")], ["butter"], {}, {}).can_cook
    assert match_recipe([_line("Floury Potatoes")], ["potato"], {}, {}).can_cook


def test_ground_ginger_stands_in_for_a_generic_ginger_line_and_the_reverse_is_only_partial() -> None:
    assert compare_specificity("ginger", "ground ginger") == "full"
    assert compare_specificity("ground ginger", "ginger") == "partial"


def test_an_expiring_item_is_used_by_a_recipe_that_wants_it_in_a_finer_form() -> None:
    expiring = [{"name": "butter", "days_remaining": 1}]
    assert expiring_uses([{"name": normalize_ingredient("Unsalted Butter")}], expiring)  # was missed
    # chicken in the pantry, "chicken thighs" in the recipe: a partial match, and the chicken is still cooked
    chicken = [{"name": "chicken", "days_remaining": 1}]
    assert not expiring_uses([], chicken)
    assert expiring_uses([], chicken, partial_items=[{"name": "chicken thigh"}])


def test_nutrition_keeps_what_changes_it_though_matching_drops_it() -> None:
    assert normalize_ingredient("Unsalted Butter") == "butter"
    assert nutrition_key("Unsalted Butter") == "unsalted butter"
    table = load_nutrition_entries()
    assert table["unsalted butter"]["sodium"] < 50 < table["butter"]["sodium"]  # 11 mg against 643
    assert table["semi skimmed milk"]["calories"] < table["milk"]["calories"]


def test_two_names_for_one_key_in_the_nutrition_table_resolve_to_the_plain_entry_in_either_order() -> None:
    from mealsight.seed.load_nutrition import nutrition_table

    plain, variety = {"carbs": 17.0}, {"carbs": 17.5}
    assert nutrition_table({"charlotte potato": variety, "potatoes": plain})["potato"] == plain
    assert nutrition_table({"potatoes": plain, "charlotte potato": variety})["potato"] == plain
    assert nutrition_table({"charlotte potato": variety})["potato"] == variety  # a variety fills a gap

    assert load_nutrition_entries()["potato"]["carbs"] == 17.0


def test_the_volume_chart_is_keyed_by_the_matching_key_of_its_wording() -> None:
    from mealsight.pantry.line_weight import _VOLUME_BY_KEY

    # every chart row whose wording carries a stripped modifier is found under the plain key (a held density
    # still comes first for these four, so the row is the fallback, not the answer)
    assert {"butter", "olive oil", "yogurt", "milk"} <= set(_VOLUME_BY_KEY)
