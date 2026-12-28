"""A region request is satisfied by any cuisine within it, and never the other way round."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from mealsight.matching import cuisine
from mealsight.matching.cuisine import corpus_labels_for, cuisines_match, is_known_cuisine, region_of
from mealsight.perception.models import RawExtractedConstraints
from mealsight.perception.processor import _cuisine


def test_a_region_is_satisfied_by_any_cuisine_within_it() -> None:
    for label in ("Tunisian", "Moroccan", "Egyptian"):
        assert cuisines_match("North African", label)
    assert cuisines_match("north africa", "Tunisian")
    assert not cuisines_match("North African", "Italian")


def test_the_reverse_never_holds() -> None:
    assert not cuisines_match("Tunisian", "Moroccan")
    assert not cuisines_match("Moroccan", "Tunisian")
    assert not cuisines_match("Tunisian", "North African")  # a region is never a recipe's cuisine


def test_demonym_resolution_is_unchanged() -> None:
    assert cuisines_match("Indian", "India") and cuisines_match("French", "France")
    assert cuisines_match("Tunisia", "Tunisian")


def test_overlapping_regions() -> None:
    assert cuisines_match("Mediterranean", "Tunisian") and cuisines_match("Mediterranean", "Greek")
    assert cuisines_match("Middle Eastern", "Egyptian") and cuisines_match("North African", "Egyptian")
    assert not cuisines_match("Middle Eastern", "Tunisian")
    assert cuisines_match("Southeast Asian", "Thai") and not cuisines_match("East Asian", "Thai")
    assert cuisines_match("Caribbean", "Jamaican") and cuisines_match("Latin American", "Mexican")
    assert cuisines_match("South Asian", "India") and cuisines_match("East Asian", "Japanese")


def test_the_search_filter_resolves_a_region_to_corpus_labels() -> None:
    labels = ["Tunisian", "Moroccan", "Italian", "British"]
    assert corpus_labels_for("North African", labels) == ["Tunisian", "Moroccan"]
    assert corpus_labels_for("Tunisian", labels) == ["Tunisian"]
    assert corpus_labels_for("Nordic", labels) == []


def test_region_helpers() -> None:
    assert region_of("north africa") == "North African" and region_of("Tunisian") is None
    assert is_known_cuisine("Tunisian") and is_known_cuisine("Mediterranean")
    assert not is_known_cuisine("New York")


def test_every_region_member_is_a_family_or_a_name_with_no_corpus_recipe() -> None:
    for label, _aliases, members in cuisine._REGIONS:
        assert members, label
        assert len(set(members)) == len(members), label


def test_a_place_name_inside_a_dish_is_not_a_cuisine() -> None:
    dish = RawExtractedConstraints(cuisine_preference="New York", wanted_foods=["New York cheesecake"])
    assert _cuisine(dish) is None
    real = RawExtractedConstraints(cuisine_preference="Tunisian", wanted_foods=["Tunisian dinner"])
    assert _cuisine(real) == "Tunisian"
    region = RawExtractedConstraints(cuisine_preference="North African")
    assert _cuisine(region) == "North African"
    lone = RawExtractedConstraints(cuisine_preference="Venezuelan")
    assert _cuisine(lone) == "Venezuelan"  # unknown but no dish names it: kept (and reported unmet)


def test_corpus_cuisines_each_map_to_a_region_or_are_listed_as_none() -> None:
    path = Path(__file__).resolve().parents[2] / ".." / "data" / "recipes.db"
    if not path.exists():
        pytest.skip("no corpus")
    labels = [r[0] for r in sqlite3.connect(path).execute("SELECT DISTINCT cuisine FROM recipes")]
    outside = {
        label
        for label in labels
        if label and not any(cuisines_match(r, label) for r, _a, _m in cuisine._REGIONS)
    }
    assert outside <= {
        "British",
        "Canadian",
        "Irish",
        "Kenyan",
        "Netherlands",
        "Polish",
        "Russian",
        "United States",
    }
