"""No recipe may carry a dietary tag that its own ingredient list contradicts.

Found 2026-12-26: Kedgeree (smoked haddock), Oxtail with broad beans (tagged vegan too), Pilchard
puttanesca and four other fish dishes were tagged vegetarian, 13 recipes made with pastry, biscuits or
pasta were tagged gluten-free, and feta and creme fraiche recipes were tagged dairy-free. The tags came
from a blocklist in the seeder that was narrower than the lexicon enforcing the restriction at request
time. The two are now ONE definition (mealsight.matching.diet), and these tests hold the stored data to it:

  * the committed snapshot (what CI seeds from) and the live corpus both pass tag_violations for every
  tag they carry;
  * the stored tags are exactly what derive_dietary_tags gives today, so editing the lexicon without
  re-tagging   (`python -m mealsight.seed.snapshot retag`, then `retag-db`) fails here instead of leaving
  stale tags;
  * a deliberately corrupted tag is caught, so the check itself cannot silently stop working;
  * the seeder derives tags from the shared lexicon and the old blocklist is gone.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from typing import Any

import pytest

from mealsight.db import get_recipe_db
from mealsight.matching import diet
from mealsight.seed import recipe_parsing, recipes_from_mealdb
from mealsight.seed.snapshot import snapshot_path
from tests.corpus import requires_seeded_corpus

TAGS = ("vegetarian", "vegan", "dairy_free", "gluten_free", "nut_free")


def contradictions(rows: Iterable[tuple[str, str, Sequence[str], Sequence[str]]]) -> list[str]:
    """(id, name, tags, ingredient names) -> one line per tag the ingredients contradict."""
    out: list[str] = []
    for recipe_id, name, tags, ingredients in rows:
        for tag in TAGS:
            if tag in tags:
                for why in diet.tag_violations(tag, ingredients):
                    out.append(f"{name.strip()} ({recipe_id}) is tagged {tag} but contains {why}")
    return out


def stale(rows: Iterable[tuple[str, str, Sequence[str], Sequence[str]]]) -> list[str]:
    out: list[str] = []
    for recipe_id, name, tags, ingredients in rows:
        derived = sorted(diet.derive_dietary_tags(ingredients))
        if sorted(t for t in tags if t in TAGS) != derived:
            out.append(f"{name.strip()} ({recipe_id}): stored {sorted(tags)}, derived {derived}")
    return out


def _snapshot_rows() -> list[tuple[str, str, list[str], list[str]]]:
    recipes: list[dict[str, Any]] = json.loads(snapshot_path().read_text())["recipes"]
    return [
        (
            r["id"],
            r["name"],
            json.loads(r["dietary_tags"] or "[]"),
            [i["name"] for i in json.loads(r["ingredients"])],
        )
        for r in recipes
    ]


async def _live_rows() -> list[tuple[str, str, list[str], list[str]]]:
    db = get_recipe_db()
    try:
        rows = await db.fetch_all("SELECT id, name, dietary_tags, ingredients FROM recipes")
    finally:
        await db.close()
    return [
        (
            r["id"],
            r["name"],
            json.loads(r["dietary_tags"] or "[]"),
            [i["name"] for i in json.loads(r["ingredients"])],
        )
        for r in rows
    ]


def test_committed_snapshot_tags_do_not_contradict_ingredients() -> None:
    assert contradictions(_snapshot_rows()) == []


def test_committed_snapshot_tags_are_what_the_lexicon_derives() -> None:
    assert stale(_snapshot_rows()) == [], "re-tag: python -m mealsight.seed.snapshot retag"


@requires_seeded_corpus
async def test_live_corpus_tags_do_not_contradict_ingredients() -> None:
    assert contradictions(await _live_rows()) == []


@requires_seeded_corpus
async def test_live_corpus_tags_are_what_the_lexicon_derives() -> None:
    assert stale(await _live_rows()) == [], "re-tag: python -m mealsight.seed.snapshot retag-db"


@pytest.mark.parametrize(
    ("name", "tag", "ingredients", "offender"),
    [
        ("Kedgeree", "vegetarian", ["Rice", "Smoked Haddock", "Egg"], "haddock"),
        ("Oxtail with broad beans", "vegan", ["Oxtail", "Broad Beans"], "oxtail"),
        ("Pilchard puttanesca", "vegetarian", ["Spaghetti", "Pilchards", "Black Olives"], "pilchard"),
        ("Escovitch Fish", "vegan", ["Red Snapper", "Onion"], "snapper"),
        ("Rocky Road Fudge", "vegetarian", ["Miniature Marshmallows", "Chocolate"], "marshmallow"),
        ("Yaki Udon", "vegan", ["Udon Noodles", "Worcestershire Sauce"], "worcestershire"),
        ("Spotted Dick", "vegetarian", ["Suet", "Flour", "Currants"], "suet"),
        ("Mince Pies", "vegetarian", ["Mincemeat", "Pastry"], "mincemeat"),
        ("Shakshuka", "dairy_free", ["Eggs", "Tomatoes", "Feta"], "feta"),
        ("Apple Tart", "gluten_free", ["Apples", "Puff Pastry"], "pastry"),
        ("Fool", "nut_free", ["Blackberries", "Hazlenuts"], "hazlenut"),
    ],
)
def test_a_deliberately_corrupted_tag_is_caught(
    name: str, tag: str, ingredients: list[str], offender: str
) -> None:
    found = contradictions([("x1", name, [tag], ingredients)])
    assert found, f"{name} tagged {tag} was not flagged"
    assert offender in found[0]
    # and the lexicon would not have granted the tag in the first place
    assert tag not in diet.derive_dietary_tags(ingredients)


def test_things_that_look_like_violations_but_are_not_are_left_alone() -> None:
    assert contradictions([("x2", "Coq au vin", ["nut_free"], ["Chestnut Mushroom", "Rice"])]) == []
    assert "nut_free" in diet.derive_dietary_tags(
        ["Chestnut Mushroom", "Butternut Squash", "Nutmeg", "Coconut Milk"]
    )
    assert "gluten_free" in diet.derive_dietary_tags(["Rice Flour", "Corn Tortillas", "Rice Noodles"])
    assert "vegetarian" in diet.derive_dietary_tags(
        ["Parmesan", "Gruyère", "Kidney Beans"]
    )  # rennet cheese: a decision


def test_there_is_one_lexicon_and_the_seeder_uses_it() -> None:
    assert recipes_from_mealdb.derive_dietary_tags is diet.derive_dietary_tags
    for old in (
        "MEAT_TERMS",
        "DAIRY_TERMS",
        "EGG_TERMS",
        "HONEY_TERMS",
        "GLUTEN_TERMS",
        "NUT_TERMS",
        "derive_dietary_tags",
    ):
        assert not hasattr(recipe_parsing, old), (
            f"recipe_parsing.{old} is a second lexicon; use mealsight.matching.diet"
        )
