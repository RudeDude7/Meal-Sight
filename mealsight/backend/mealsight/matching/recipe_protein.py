"""The protein a recipe is about: ONE definition, used by Taste insights, the repetition check, the learned
protein preferences and the meal-plan cards, so they cannot disagree.

It answers "what would someone say this dish is made around", and is allowed to answer "none". It is not
"what is essential to the recipe": seed.recipe_parsing.assign_importances asks that and borrows a protein
list to do it (see the comment there).

The vocabulary is mealsight.matching.protein's (the same one the ranking and the stated-protein reasoning use,
with its rule that stock, sauce, paste, cube and the like only flavour a dish), plus what a recipe's protein
needs and a request does not: tofu, tempeh, paneer, offal, legumes, eggs.

Order of claims:
  1. an animal protein or tofu, tempeh, paneer: the first one named, in ingredient order;
  2. a legume (chickpeas, lentils, beans that are not a vegetable or a flavouring);
  3. an egg, and only when the egg is plausibly the dish: the recipe is not a dessert, does not have the
     baking signature (flour with sugar or a raising agent), and (by 1 and 2) has nothing else to be the
     protein. An egg is the protein of shakshuka and of an omelette and an ingredient of a cookie; nothing
     in the ingredient list tells them apart by quantity (24 eggs in kafteji, 4 in shakshuka and in a cake)
     or by position, so the recipe's own category and its baking signature decide, and where they say
     baking the answer is "none" rather than a guess.
"""

from __future__ import annotations

from collections.abc import Iterable

from mealsight.matching.normalize import normalize_ingredient
from mealsight.matching.protein import FISH, FLAVOURING_WORDS, POULTRY, RED_MEAT, SHELLFISH

# Not in matching.protein's groups (and not added there: those sets also enforce dietary restrictions).
_EXTRA_ANIMAL = frozenset(
    {"squid", "octopus", "calamari", "goat", "kidney", "liver", "oxtail", "tripe", "prosciutto", "pancetta"}
    | {"gammon", "rabbit", "pheasant", "partridge", "scallop", "clam", "mussel", "oyster"}
    | {"pilchard", "meat"}
)
ANIMAL_PROTEINS = SHELLFISH | FISH | POULTRY | RED_MEAT | _EXTRA_ANIMAL
PLANT_PROTEINS = frozenset({"tofu", "tempeh", "paneer"})
LEGUME_WORDS = frozenset({"chickpea", "lentil", "dal", "dhal", "edamame"})
# "bean" alone is a legume; these make it a vegetable or a flavouring.
NOT_A_LEGUME_BEAN = frozenset({"green", "runner", "string", "french", "vanilla", "coffee", "cocoa", "sprout"})
# "egg plant" is an aubergine; these are made with egg but are not eggs.
NOT_AN_EGG = frozenset({"plant", "noodle", "pasta", "wash", "replacer", "substitute", "free"})
SUGAR_WORDS = frozenset({"sugar", "syrup", "treacle", "molasses", "honey"})
FLOUR_WORDS = frozenset({"flour"})
LEAVENING_WORDS = frozenset({"yeast"})  # and "baking powder" / "baking soda", which are two words
# What a label says for words that name one animal.
_LABEL = {
    "shrimp": "prawn",
    "steak": "beef",
    "brisket": "beef",
    "calamari": "squid",
    "prosciutto": "ham",
    "gammon": "ham",
    "pancetta": "bacon",
}


def _words(name: str) -> list[str]:
    words = normalize_ingredient(name).split()
    return [] if FLAVOURING_WORDS & set(words) else words


def _animal_or_plant(words: list[str]) -> str | None:
    for word in words:
        if word == "kidney" and "bean" in words:
            continue  # a kidney bean is a legume, not an organ
        if word in ANIMAL_PROTEINS or word in PLANT_PROTEINS:
            return _LABEL.get(word, word)
    return None


def _legume(words: list[str]) -> str | None:
    for index, word in enumerate(words):
        if word in LEGUME_WORDS:
            return word
        if word == "bean" and not NOT_A_LEGUME_BEAN & set(words):
            return "bean"
        if word in ("pea", "peas") and index > 0 and words[index - 1] in ("split", "eyed"):
            return "split pea" if words[index - 1] == "split" else "black eyed pea"
    return None


def _is_egg(words: list[str]) -> bool:
    return "egg" in words and not NOT_AN_EGG & set(words)


def _has_baking_signature(all_words: list[list[str]]) -> bool:
    """Flour together with sugar or a raising agent: a cake, a dough, a batter. (Flour alone is not enough: a
    quiche's pastry has flour, and its egg is the point.)"""
    flat = {w for words in all_words for w in words}
    raising = bool(LEAVENING_WORDS & flat) or any(
        "baking" in words and ("powder" in words or "soda" in words) for words in all_words
    )
    return bool(FLOUR_WORDS & flat) and (bool(SUGAR_WORDS & flat) or raising)


def recipe_protein(ingredient_names: Iterable[str], meal_type: str | None = None) -> str | None:
    """The protein this recipe is made around, or None when it cannot be told (or there is none)."""
    names = list(ingredient_names)
    # Flavouring-only names (stock, sauce, paste...) are skipped for the protein, but still say what the
    # recipe is (a baking signature is sugar and flour, never a stock).
    protein_words = [_words(n) for n in names]
    for words in protein_words:
        if (found := _animal_or_plant(words)) is not None:
            return found
    for words in protein_words:
        if (found := _legume(words)) is not None:
            return found
    if (meal_type or "").lower() == "dessert":
        return None
    if _has_baking_signature([normalize_ingredient(n).split() for n in names]):
        return None
    return "egg" if any(_is_egg(words) for words in protein_words) else None
