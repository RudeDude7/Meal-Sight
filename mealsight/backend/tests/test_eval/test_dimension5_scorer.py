"""Dimension 5 must judge a restriction from the recipe's ingredients, never from the tag the system produced.

A scorer that read the corpus tag would pass any recipe the system tagged, so it could not fail when a tag
was wrong (the Dimension 2 tautology, found there on 2026-12-26 and here on 2026-12-31)."""

from __future__ import annotations

import json
import sqlite3

import pytest

from eval.analysis import Candidate
from eval.cases5 import Aspect
from eval.dimension2 import restriction_violations
from eval.dimension5 import in_aligned_set
from mealsight.config.settings import settings
from tests.corpus import requires_seeded_corpus

_CORPUS = settings.recipes_db_path


def _candidate(names: list[str], tags: list[str]) -> Candidate:
    return Candidate("r", "R", None, None, names, 0.5, True, [], tags=tags)


def test_a_vegetarian_tag_on_a_recipe_with_chicken_is_not_aligned() -> None:
    assert not in_aligned_set(
        Aspect("restriction", "vegetarian"), _candidate(["Chicken", "Rice"], ["vegetarian"])
    )


def test_a_recipe_with_no_tag_but_clean_ingredients_is_aligned() -> None:
    assert in_aligned_set(Aspect("restriction", "vegetarian"), _candidate(["Lentils", "Rice"], []))


@pytest.mark.parametrize(
    "meat", ["Prosciutto", "Pancetta", "Gammon", "Rabbit", "Meatball", "Dripping", "Kidney", "Bone Broth"]
)
def test_the_scorers_own_vegetarian_rules_know_these_meats(meat: str) -> None:
    assert restriction_violations("vegetarian", [meat])  # a recipe wrapped in prosciutto once passed


def test_a_kidney_bean_is_not_an_organ() -> None:
    assert restriction_violations("vegetarian", ["Kidney Beans"]) == []


@requires_seeded_corpus
def test_on_the_real_corpus_no_vegetarian_tag_contradicts_its_ingredients() -> None:
    conn = sqlite3.connect(f"file:{_CORPUS}?mode=ro", uri=True)
    rows = conn.execute("SELECT name, dietary_tags, ingredients FROM recipes").fetchall()
    contradictions = [
        name
        for name, tags, ingredients in rows
        if "vegetarian" in json.loads(tags or "[]")
        and restriction_violations("vegetarian", [i["name"] for i in json.loads(ingredients)])
    ]
    assert contradictions == []
