"""The one definition of "the protein a recipe is made around", and what it says about the real corpus."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

import pytest

from eval.provenance import component_versions
from mealsight.agent.meal_planner import _candidate_from
from mealsight.config.settings import settings
from mealsight.matching import recipe_protein as module
from mealsight.matching.recipe_protein import recipe_protein
from mealsight.user_intelligence.scoring import derive_protein
from tests.corpus import requires_seeded_corpus

_CORPUS = settings.recipes_db_path

# ---- the rules, on small hand-written recipes ----


@pytest.mark.parametrize(
    ("names", "meal_type", "expected"),
    [
        (["Eggs", "Tomatoes", "Red Onions", "Feta"], "main", "egg"),
        (["Eggs", "Flour", "Sugar", "Butter"], "main", None),  # baking signature
        (["Eggs", "Flour", "Baking Powder", "Milk"], "main", None),  # a raised dough
        (["Eggs", "Flour", "Butter", "Cream"], "main", "egg"),  # a quiche's pastry is not baking
        (["Eggs", "Sugar", "Butter"], "dessert", None),  # a dessert's egg is an ingredient
        (["Eggs", "Bacon", "Spaghetti"], "main", "bacon"),  # something else to be the protein
        (["Egg Yolks", "Chicken Stock", "Chicken"], "main", "chicken"),
        (["Egg Plants", "Tomatoes"], "main", None),  # an aubergine
        (["Egg Noodles", "Cabbage"], "main", None),
        (["Chicken Stock", "Peas", "Mushrooms"], "main", None),  # a stock flavours, it is not the protein
        (["Thai fish sauce", "Rice noodles"], "main", None),
        (["Chicken Stock Cube", "Beef", "Onion"], "main", "beef"),
        (["Lentils", "Carrots"], "main", "lentil"),
        (["Chickpeas", "Cumin"], "main", "chickpea"),
        (["Kidney Beans", "Rice"], "main", "bean"),
        (["Green Beans", "Garlic"], "main", None),  # a vegetable
        (["Vanilla Bean", "Cream"], "main", None),
        (["Split Peas", "Onion"], "main", "split pea"),
        (["Black Eyed Peas", "Rice"], "main", "black eyed pea"),
        (["Frozen Peas", "Onion"], "main", None),  # a bare pea is a vegetable
        (["Chicken", "Lentils"], "main", "chicken"),  # an animal protein first
        (["Smoked Haddock", "Rice"], "main", "haddock"),
        (["Steak", "Kidney"], "main", "beef"),
        (["Doner Meat", "Fries"], "main", "meat"),
        (["Prosciutto", "Brie"], "side", "ham"),
        (["Tofu", "Soy Sauce"], "main", "tofu"),
        (["Shrimp", "Rice"], "main", "prawn"),  # two names for one animal
    ],
)
def test_the_rule(names: list[str], meal_type: str, expected: str | None) -> None:
    assert recipe_protein(names, meal_type) == expected


def test_a_missing_meal_type_falls_back_on_the_baking_signature() -> None:
    assert recipe_protein(["Eggs", "Flour", "Sugar"]) is None
    assert recipe_protein(["Eggs", "Tomatoes"]) == "egg"


def test_ingredient_order_inside_a_tier_decides_and_is_not_left_to_set_order() -> None:
    assert recipe_protein(["Prawns", "Chicken"], "main") == "prawn"
    assert recipe_protein(["Chicken", "Prawns"], "main") == "chicken"


def test_the_lexicon_is_registered_in_provenance() -> None:
    before = component_versions()["recipe_protein"]
    original = module.SUGAR_WORDS
    try:
        module.SUGAR_WORDS = original | {"agave"}  # type: ignore[misc]
        assert component_versions()["recipe_protein"] != before
    finally:
        module.SUGAR_WORDS = original  # type: ignore[misc]
    assert component_versions()["recipe_protein"] == before


# ---- the real corpus ----


def _corpus() -> list[dict[str, Any]]:
    conn = sqlite3.connect(f"file:{_CORPUS}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    rows = [dict(r) for r in conn.execute("SELECT * FROM recipes")]
    conn.close()
    for row in rows:
        row["names"] = [i["name"] for i in json.loads(row["ingredients"])]
    return rows


def _protein_by_name() -> dict[str, str | None]:
    return {r["name"]: recipe_protein(r["names"], r["meal_type"]) for r in _corpus()}


@requires_seeded_corpus
@pytest.mark.parametrize(
    "title", ["Shakshuka", "Chakchouka ", "Spanish Tortilla", "Kafteji", "French Omelette"]
)
def test_the_egg_dishes_keep_egg(title: str) -> None:
    assert _protein_by_name()[title] == "egg"


@requires_seeded_corpus
@pytest.mark.parametrize(
    "title",
    [
        "Pancakes",
        "Peanut Butter Cookies",
        "Vegan Chocolate Cake",
        "Cream Cheese Tart",
        "Sugar Pie",
        "Pierogi (Polish Dumplings)",
        "Home-made Mandazi",
    ],
)
def test_baked_goods_claim_no_protein(title: str) -> None:
    assert _protein_by_name()[title] is None


@requires_seeded_corpus
def test_the_real_protein_wins_over_a_listed_first_egg() -> None:
    found = _protein_by_name()
    assert found["Tuna Nicoise"] == "tuna"
    assert found["Spaghetti alla Carbonara"] == "bacon"
    assert found["Salmon Eggs Eggs Benedict"] == "salmon"
    assert found["Steak and Kidney Pie"] == "beef"


@requires_seeded_corpus
def test_a_recipe_that_names_a_legume_gets_one() -> None:
    rows = _corpus()
    with_legume = [
        r
        for r in rows
        if any(w in n.lower() for n in r["names"] for w in ("lentil", "chickpea", "bean"))
        and recipe_protein(r["names"], r["meal_type"]) is None
    ]
    # what remains has only a vegetable or flavouring bean (a green bean, a vanilla bean), never a pulse
    for row in with_legume:
        assert not any(w in n.lower() for n in row["names"] for w in ("lentil", "chickpea", "kidney bean")), (
            row["name"]
        )


@requires_seeded_corpus
def test_a_stock_or_sauce_is_not_the_protein_and_an_aubergine_is_not_an_egg() -> None:
    found = _protein_by_name()
    assert found["Egg Drop Soup"] is None
    assert found["Laksa King Prawn Noodles"] == "prawn"
    for title in found:
        if "Eggplant" in title:
            assert found[title] != "egg"


@requires_seeded_corpus
def test_no_dessert_in_the_corpus_claims_a_protein() -> None:
    assert [
        r["name"] for r in _corpus() if r["meal_type"] == "dessert" and recipe_protein(r["names"], "dessert")
    ] == []


@requires_seeded_corpus
def test_taste_insights_and_the_plan_cards_cannot_disagree_on_any_recipe() -> None:
    for row in _corpus():
        match_data = {"matched_items": [{"name": n} for n in row["names"]], "missing_items": []}
        candidate = _candidate_from(row["id"], row, match_data, {}, {})
        assert candidate.protein_type == derive_protein(row["names"], row["meal_type"]), row["name"]
