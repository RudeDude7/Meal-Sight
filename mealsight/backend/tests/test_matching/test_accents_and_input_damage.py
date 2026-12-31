"""The match key must not damage what was typed: accents fold instead of becoming spaces, a verb keeps its
"s", a possessive keeps its word, and stripping a container leaves no dangling preposition."""

from __future__ import annotations

import json
import sqlite3
import unicodedata

import pytest

from eval.provenance import component_versions
from mealsight.config.settings import settings
from mealsight.matching import normalize as normalize_module
from mealsight.matching.normalize import fold_accents, normalize_ingredient, singularize_word
from mealsight.matching.synonyms import resolve_canonical
from tests.corpus import requires_seeded_corpus

_CORPUS = settings.recipes_db_path


@pytest.mark.parametrize(
    ("typed", "key"),
    [
        ("Crème fraîche", "creme fraiche"),
        ("jalapeño", "jalapeno"),
        ("Café au lait", "cafe au lait"),
        ("açaí", "acai"),
        ("Gruyère", "gruyere"),
        ("Tomato Purée", "tomato puree"),
        ("Straße", "strasse"),
        ("Œuf", "oeuf"),
        ("Øl", "ol"),
        ("pâté", "pate"),
    ],
)
def test_an_accented_name_folds_to_its_plain_spelling(typed: str, key: str) -> None:
    assert normalize_ingredient(typed) == key


def test_the_accented_and_plain_spellings_are_one_ingredient_both_ways() -> None:
    assert normalize_ingredient("creme fraiche") == normalize_ingredient("Crème fraîche")
    assert normalize_ingredient("Crème fraîche") == normalize_ingredient("CRÈME FRAÎCHE")


def test_the_gruyere_synonym_row_resolves_again() -> None:
    synonyms = {normalize_ingredient("gruyère"): normalize_ingredient("gruyere")}
    assert list(synonyms) == ["gruyere"]  # the row used to normalise to "gruy re" and could never match
    assert resolve_canonical(normalize_ingredient("Gruyère"), {"gruyere": "gruyere"}) == "gruyere"


def test_letters_of_other_scripts_are_still_not_an_ingredient() -> None:
    assert fold_accents("寿司") == "寿司" and normalize_ingredient("寿司") == ""


def test_a_hedge_sentence_survives_with_its_verb_intact() -> None:
    assert normalize_ingredient("Meat looks like ham or pork") == "meat looks like ham or pork"
    assert normalize_ingredient("Meat looks like pork or beef") == "meat looks like pork or beef"


@pytest.mark.parametrize("word", ["looks", "seems", "appears", "contains", "gives", "holds", "uses"])
def test_a_verb_form_is_not_a_plural(word: str) -> None:
    assert singularize_word(word) == word


@pytest.mark.parametrize(
    ("plural", "singular"),
    [("chillies", "chilli"), ("cookies", "cookie"), ("cheeses", "cheese"), ("glasses", "glass")],
)
def test_the_plural_rules_give_the_word_a_person_would_type(plural: str, singular: str) -> None:
    assert singularize_word(plural) == singular
    assert normalize_ingredient(plural) == normalize_ingredient(singular)


@pytest.mark.parametrize(
    "word",
    ["citrus", "asparagus", "hummus", "status", "this", "plus", "brussels", "octopus", "cactus", "bonus"],
)
def test_a_word_that_only_looks_plural_is_left_alone(word: str) -> None:
    assert singularize_word(word) == word


@pytest.mark.parametrize("typed", ["strawberries in container", "strawberries in a container"])
def test_stripping_a_container_leaves_no_dangling_preposition(typed: str) -> None:
    assert normalize_ingredient(typed) == "strawberry"


def test_a_preposition_inside_a_name_is_kept() -> None:
    assert normalize_ingredient("tuna in brine") == "tuna in brine"


@pytest.mark.parametrize(
    ("typed", "key"),
    [
        ("Hellmann's mayo", "hellmann mayo"),
        ("Baker’s yeast", "baker yeast"),
        ("Mac & Cheese", "mac and cheese"),
    ],
)
def test_an_apostrophe_or_ampersand_does_not_split_a_word(typed: str, key: str) -> None:
    assert normalize_ingredient(typed) == key


def test_the_fold_table_and_the_other_input_rules_are_registered_in_provenance() -> None:
    before = component_versions()["matcher_normalization"]
    original = dict(normalize_module.ACCENT_LETTER_MAP)
    try:
        normalize_module.ACCENT_LETTER_MAP["ß"] = "s"
        assert component_versions()["matcher_normalization"] != before
    finally:
        normalize_module.ACCENT_LETTER_MAP.clear()
        normalize_module.ACCENT_LETTER_MAP.update(original)
    assert component_versions()["matcher_normalization"] == before


@requires_seeded_corpus
def test_a_recipe_ingredient_with_an_accent_matches_the_plain_pantry_name() -> None:
    conn = sqlite3.connect(f"file:{_CORPUS}?mode=ro", uri=True)
    rows = dict(conn.execute("SELECT name, ingredients FROM recipes").fetchall())
    keys = {normalize_ingredient(i["name"]) for i in json.loads(rows["Lamb Rogan josh"])}
    assert "tomato puree" in keys  # a pantry row "tomato puree" matches it; before it was "tomato pur e"
    fish = {normalize_ingredient(i["name"]) for i in json.loads(rows["Fish pie"])}
    assert "gruyere" in fish


_VULGAR_FRACTIONS = [chr(c) for c in range(0x110000) if "<fraction>" in unicodedata.decomposition(chr(c))]


def test_every_vulgar_fraction_glyph_is_found_for_the_tests_below() -> None:
    assert (
        len(_VULGAR_FRACTIONS) == 20
    )  # the fifteen the parser knew, ⅐ ⅑ ⅒, ↉ and ⅟, and the rest of Unicode's


@pytest.mark.parametrize("glyph", _VULGAR_FRACTIONS)
def test_a_vulgar_fraction_in_a_name_is_a_quantity_and_does_not_reach_the_key(glyph: str) -> None:
    assert normalize_ingredient(f"{glyph} avocado") == "avocado"
    assert (
        normalize_ingredient(f"1{glyph} avocados") == "1 avocado"
    )  # the digit stays, as "1 avocado" always did


def test_an_ascii_fraction_in_a_name_is_exactly_what_it_was() -> None:
    assert normalize_ingredient("1/2 cup flour") == "1 2 cup flour"
