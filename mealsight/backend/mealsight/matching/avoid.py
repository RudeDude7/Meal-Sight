"""Deterministic enforcement of avoid lists.

Until this module existed, avoid_ingredients and avoid_dishes reached the
single-request pipeline only as text in the reasoning prompt, so whether a
recipe containing an avoided ingredient got recommended depended on the
language model obeying an instruction. A nut-allergy request extracted as
avoid_ingredients=["nut"] (which the extraction model does, sometimes in
place of the dietary tag) therefore excluded nothing in code, and the old
exact-name match used by the multi-day planner could never connect "nut" to
"almonds" anyway.

This is the code-level check. Matching is whole-word ("egg" never matches
"eggplant", "nut" never matches "coconut"), and category words that name no
ingredient literally expand to their members.
"""

from __future__ import annotations

import re

_PUNCT = re.compile(r"[^\w\s]")
_PAREN = re.compile(r"\([^)]*(?:\)|$)")

ALLERGEN_GROUPS: dict[str, frozenset[str]] = {
    "shellfish": frozenset(
        {
            "shrimp",
            "prawn",
            "crab",
            "lobster",
            "clam",
            "mussel",
            "oyster",
            "scallop",
            "crayfish",
            "langoustine",
        }
    ),
    "seafood": frozenset(
        {
            "shrimp",
            "prawn",
            "crab",
            "lobster",
            "clam",
            "mussel",
            "oyster",
            "scallop",
            "crayfish",
            "langoustine",
            "fish",
            "salmon",
            "tuna",
            "cod",
            "haddock",
            "mackerel",
            "trout",
            "anchovy",
            "sardine",
            "pilchard",
            "squid",
            "octopus",
        }
    ),
    "nut": frozenset(
        {
            "almond",
            "walnut",
            "cashew",
            "pecan",
            "hazelnut",
            "pistachio",
            "macadamia",
            "peanut",
            "pine nut",
            "brazil nut",
            "chestnut",
            "nutella",
            "marzipan",
            "praline",
            "nut butter",
            # The corpus's own spelling of "hazelnut" (TheMealDB: "Hazlenuts"); a misspelling that slips
            # past the word above would let a recipe with hazelnuts earn the nut-free tag.
            "hazlenut",
        }
    ),
    # Also the dairy test for the vegan and dairy-free recipe tags (mealsight.matching.diet), so a cheese the
    # list does not name (feta, creme fraiche) is both a missed tag and a missed avoid.
    "dairy": frozenset(
        {
            "milk",
            "cheese",
            "butter",
            "cream",
            "yogurt",
            "yoghurt",
            "ghee",
            "whey",
            "casein",
            "buttermilk",
            "parmesan",
            "mozzarella",
            "cheddar",
            "ricotta",
            "mascarpone",
            "paneer",
            "custard",
            "feta",
            "creme fraiche",
            "gruyere",
            "gruyère",  # the corpus spells it with the accent; the word matcher does not fold accents
            "parmigiano reggiano",  # the named DOP cheese; "parmigiano-reggiano" hyphen-folds to this
            "stilton",
            "brie",
            "halloumi",
            "half and half",
        }
    ),
    "cilantro": frozenset({"coriander"}),
    "coriander": frozenset({"cilantro"}),
}


def _singular(word: str) -> str:
    if word.endswith("ies") and len(word) > 3:
        return word[:-3] + "y"
    if word.endswith(("shes", "ches", "xes", "zes", "oes")):
        return word[:-2]
    if word.endswith("s") and not word.endswith("ss") and len(word) > 3:
        return word[:-1]
    return word


def words(phrase: str) -> list[str]:
    text = _PUNCT.sub("", _PAREN.sub(" ", phrase.lower()).replace("-", " "))
    return [_singular(w) for w in text.split() if w]


def _contains_run(haystack: list[str], needle: list[str]) -> bool:
    n = len(needle)
    return n > 0 and any(haystack[i : i + n] == needle for i in range(len(haystack) - n + 1))


# PLANT-BASED FOODS NAMED AFTER DAIRY. "Almond milk", "coconut cream", "peanut butter" and "butter
# beans" contain the dairy words and no dairy. A dairy word is not a dairy hit when a plant qualifier
# comes BEFORE it in the same ingredient ("almond milk": almond precedes milk) or it is one of the
# fixed compounds below ("butter bean", "cream of tartar"). The qualifier must come first: "milk
# chocolate with almonds" is still milk. This is the ONE place that decides it, so the dairy-free and
# vegan tags, the "dairy" avoid term, the kosher meat-and-dairy check and the substitute filter all
# agree. Whether the plant ingredient is safe for another restriction is that restriction's own
# question and is unchanged: almond milk and cashew cream are still nuts for nut-free.
PLANT_QUALIFIERS: frozenset[str] = frozenset(
    {
        "almond", "oat", "soy", "soya", "coconut", "cashew", "rice", "hazelnut", "peanut", "hemp", "pea",
        "macadamia", "walnut", "pistachio", "sunflower", "cocoa", "cacao", "shea", "nut", "seed", "vegan",
        "plant based", "dairy free", "non dairy",
    }
)  # fmt: skip
NON_DAIRY_COMPOUNDS: frozenset[str] = frozenset({"butter bean", "cream of tartar", "custard powder"})
_DAIRY_WORDS: frozenset[tuple[str, ...]] = frozenset(tuple(words(m)) for m in ALLERGEN_GROUPS["dairy"])
_PLANT_RUNS = [words(q) for q in sorted(PLANT_QUALIFIERS)]
_NON_DAIRY_RUNS = [words(c) for c in sorted(NON_DAIRY_COMPOUNDS)]


def _plant_based_at(ingredient_words: list[str], start: int, needle: list[str]) -> bool:
    """Is the dairy word at ingredient_words[start:] part of a plant-based food (see PLANT_QUALIFIERS)?"""
    if tuple(needle) not in _DAIRY_WORDS:
        return False
    before = ingredient_words[:start]
    if any(_contains_run(before, run) for run in _PLANT_RUNS):
        return True
    return any(
        ingredient_words[i : i + len(run)] == run and i <= start < i + len(run)
        for run in _NON_DAIRY_RUNS
        for i in range(len(ingredient_words) - len(run) + 1)
    )


def _real_hit(ingredient_words: list[str], needle: list[str]) -> bool:
    n = len(needle)
    return any(
        ingredient_words[i : i + n] == needle and not _plant_based_at(ingredient_words, i, needle)
        for i in range(len(ingredient_words) - n + 1)
    )


def ingredient_hits(avoid_terms: list[str], ingredient_names: list[str]) -> list[str]:
    """The avoid terms that any ingredient name contains, whole-word. A dairy word inside a plant-based food
    ("almond milk", "peanut butter") is not a hit (see PLANT_QUALIFIERS)."""
    ingredient_words = [words(n) for n in ingredient_names]
    hits: list[str] = []
    for term in avoid_terms:
        term_words = words(term)
        if not term_words:
            continue
        group = ALLERGEN_GROUPS.get(" ".join(term_words), frozenset())
        needles = [term_words, *(words(member) for member in group)]
        if any(_real_hit(w, needle) for w in ingredient_words for needle in needles):
            hits.append(term)
    return hits


def dish_hits(avoid_dishes: list[str], recipe_name: str) -> list[str]:
    name_words = words(recipe_name)
    return [d for d in avoid_dishes if _contains_run(name_words, words(d))]


def implied_dietary_tags(avoid_terms: list[str]) -> list[str]:
    """Avoiding the whole nut group is the nut-free diet; apply the corpus
    tag as well so the search itself narrows, not just the later filter."""
    tags: list[str] = []
    for term in avoid_terms:
        if " ".join(words(term)) == "nut":
            tags.append("nut-free")
    return tags


# What a shopping list says beside an ingredient the user has marked as a dislike. The line stays: the recipe
# calls for it. The mark only keeps the list honest about what it is asking them to buy.
DISLIKE_NOTE = "you have this marked as a dislike"


def disliked_names(dislikes: list[str], names: list[str]) -> list[str]:
    """The names, in order, that contain something on the dislike list (the same whole-word rule as avoid)."""
    return [name for name in names if ingredient_hits(dislikes, [name])]
