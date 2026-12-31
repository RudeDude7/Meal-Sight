"""The evaluation's OWN rules for "is this the same food" and "does this recipe have a protein", written from
intent and deliberately not imported from mealsight.matching.

Dimensions 4 and 5 ask whether a recommendation used an expiring item or honoured a protein preference.
That is only a fair question against a definition the system did not write: if the scorer shared the system's
normalizer, synonym table or protein function, a change to any of them would move the answer and the grade
together, and the check could not notice (the same shape as the Dimension 2 tautology, 2026-12-26; found in
Dimension 5's restrictions and protein and in analysis.py on 2026-12-31).

WHAT "USES THE EXPIRING ITEM" MEANS HERE. A recipe uses a pantry item when one of its ingredient lines IS that
food, as a person reading both would say:
  - the same food in different words ("Tomatoes" and "tomato", "diced onions" and "onion", "scallion" and
    "spring onion"), after dropping words that describe the pack or the preparation, not the food;
  - or the pantry holds a more specific form of what the line names ("chicken thighs" cover "chicken");
  - or the line is a more specific form of the item ("red onion" uses an "onion"), because the item is still
    the main thing being cooked;
  - NEVER a different food that merely shares a word: cream is not in "cream cheese" or "sour cream", an
    onion is not a "green onion", chicken is not in "chicken stock", butter is not in "peanut butter", a
    pepper is not "black pepper".
This module is a copy of that intent. The only thing it takes from the system is the data under test.
"""

from __future__ import annotations

import re
import unicodedata

# Words that describe the pack, the size or the preparation, never the food.
_DESCRIBE = frozenset(
    {
        "a", "an", "the", "of", "and", "or", "with", "for", "to", "in", "optional",
        "fresh", "freshly", "frozen", "canned", "tinned", "dried", "raw", "cooked", "ripe", "whole", "plain",
        "large", "small", "medium", "extra", "big", "little",
        "chopped", "diced", "sliced", "minced", "grated", "shredded", "crushed", "ground", "peeled", "cubed",
        "beaten", "melted", "softened", "chilled", "finely", "roughly", "thinly",
        "boneless", "skinless", "unsalted", "salted", "free", "range",
        "can", "tin", "jar", "bag", "pack", "packet", "carton", "bottle", "box", "bunch", "handful", "piece",
        "pinch", "dash", "cup", "tbsp", "tsp", "clove",
    }
)  # fmt: skip
# A line holding one of these is a made product or a seasoning: it does not stand for the plain food.
_FLAVOURING = frozenset(
    {"stock", "broth", "bouillon", "cube", "sauce", "paste", "puree", "powder", "oil", "gravy", "extract",
     "seasoning", "essence", "flavouring", "flavoring", "spread", "syrup", "juice", "zest", "vinegar",
     "starch"}
)  # fmt: skip
# Two-word foods that are NOT their first or last word.
_COMPOUNDS = (
    ("cream", "cheese"), ("sour", "cream"), ("ice", "cream"), ("sweet", "potato"), ("peanut", "butter"),
    ("coconut", "milk"), ("coconut", "cream"), ("cocoa", "butter"), ("cocoa", "powder"), ("brown", "sugar"),
    ("icing", "sugar"), ("rice", "flour"), ("corn", "flour"), ("almond", "flour"), ("rice", "noodle"),
    ("egg", "noodle"), ("green", "onion"), ("spring", "onion"), ("butter", "bean"), ("kidney", "bean"),
    ("green", "bean"), ("black", "pepper"), ("bell", "pepper"), ("cream", "tartar"), ("baking", "powder"),
    ("baking", "soda"), ("hot", "sauce"), ("soy", "sauce"), ("fish", "sauce"), ("egg", "plant"),
    ("cherry", "tomato"), ("black", "bean"), ("pine", "nut"), ("water", "chestnut"), ("vegan", "butter"),
    ("condensed", "milk"), ("evaporated", "milk"), ("milk", "chocolate"), ("almond", "milk"),
    ("soy", "milk"), ("soya", "milk"), ("oat", "milk"), ("rice", "milk"),
)  # fmt: skip
# Words that USUALLY describe preparation but, beside these foods, make a different ingredient (someone
# holding apricots cannot cook a recipe that wants dried apricots; plain chocolate is dark, not "chocolate").
_KEEP_WITH = (
    ("frozen", "yogurt"), ("frozen", "yoghurt"), ("dried", "apricot"), ("dried", "fruit"),
    ("dried", "cranberry"), ("dried", "fig"), ("dried", "mango"), ("dried", "tomato"), ("dried", "mushroom"),
    ("ground", "almond"),
    ("ground", "hazelnut"), ("ground", "walnut"), ("ground", "pecan"), ("ground", "ginger"),
    ("plain", "chocolate"), ("whole", "wheat"), ("hot", "chocolate"), ("salted", "cod"),
)  # fmt: skip
# A way of curing the food: smoked salmon is a ready-to-eat product, not salmon to be cooked, and the reverse.
_KIND = frozenset({"smoked", "cured", "pickled", "sun"} | {pair[0] for pair in _KEEP_WITH})
# The same food under another name.
_ALIAS = {
    "aubergine": "eggplant", "courgette": "zucchini", "cilantro": "coriander", "rocket": "arugula",
    "prawn": "shrimp", "chilli": "chili", "chile": "chili", "garbanzo": "chickpea",
    "scallion": "spring onion", "capsicum": "bell pepper", "yoghurt": "yogurt"
}  # fmt: skip
_NO_STRIP_S = frozenset(
    {"hummus", "couscous", "asparagus", "molasses", "citrus", "swiss", "peas", "oats", "greens"}
)


def _ascii(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _singular(word: str) -> str:
    if word in _NO_STRIP_S or len(word) <= 3:
        return word
    if word.endswith("ies"):
        return word[:-3] + "y"
    if word.endswith(("oes", "ches", "shes", "sses", "xes")):
        return word[:-2]
    if word.endswith("ves") and word in ("loaves", "leaves", "halves"):
        return word[:-3] + "f"
    if word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


def words(name: str) -> tuple[str, ...]:
    """The food's own words: folded, singular, with pack and preparation words gone, aliases applied."""
    raw = [_singular(w) for w in re.findall(r"[a-z]+", _ascii(name).replace("-", " "))]
    keep = {
        w for pair in _KEEP_WITH for i in range(len(raw) - 1) if (raw[i], raw[i + 1]) == pair for w in pair
    }
    out: list[str] = []
    for w in raw:
        if w in _DESCRIBE and w not in keep:
            continue
        out.extend(_ALIAS.get(w, w).split())
    return tuple(out)


def _run(haystack: tuple[str, ...], needle: tuple[str, ...]) -> bool:
    n = len(needle)
    return n > 0 and any(haystack[i : i + n] == needle for i in range(len(haystack) - n + 1))


def canonical_food(name: str) -> str:
    return " ".join(words(name))


def _compounds_in(ws: tuple[str, ...]) -> set[tuple[str, ...]]:
    return {c for c in _COMPOUNDS if _run(ws, c)}


def is_same_food_or_finer(line: str, item: str) -> bool:
    """Whether a recipe line names this pantry item's food, in either direction of specificity."""
    line_w, item_w = words(line), words(item)
    if not line_w or not item_w:
        return False
    if line_w == item_w:
        return True
    for have, want in ((item_w, line_w), (line_w, item_w)):  # `have` contains all of `want`
        if not _run(have, want):
            continue
        # a made product (stock, sauce, paste...) is not the plain food unless both sides are that product
        if set(have) & _FLAVOURING != set(want) & _FLAVOURING:
            continue
        # a curing word on one side only ("smoked salmon" against "salmon") is a different product
        if (set(have) ^ set(want)) & _KIND:
            continue
        # a compound that is a different food ("cream cheese") is not its first word
        if _compounds_in(have) - _compounds_in(want):
            continue
        return True
    return False


def uses_item(recipe_ingredient_lines: list[str], pantry_item: str) -> bool:
    return any(is_same_food_or_finer(line, pantry_item) for line in recipe_ingredient_lines)


# ---- protein ---------------------------------------------------------------------------------------------

_SHELLFISH = ("shrimp", "crab", "lobster", "clam", "mussel", "oyster", "scallop", "crayfish", "langoustine")
_FISH = (
    "fish", "salmon", "tuna", "cod", "haddock", "mackerel", "trout", "sardine", "pilchard", "anchovy",
    "herring", "snapper", "sole", "halibut", "bass", "kipper", "whitebait", "carp", "monkfish", "swordfish",
)  # fmt: skip
_POULTRY = ("chicken", "turkey", "duck", "goose", "quail")
_RED = ("beef", "pork", "lamb", "veal", "mutton", "venison", "ham", "bacon", "sausage", "steak", "brisket")
_GROUPS = {
    "seafood": _FISH + _SHELLFISH + ("squid", "octopus"),
    "shellfish": _SHELLFISH,
    "fish": _FISH,
    "poultry": _POULTRY,
    "red meat": _RED,
    "meat": _RED + _POULTRY + ("meat",),
}


def _members(preference: str) -> set[str]:
    out: set[str] = set()
    for part in re.split(r"\s*(?:,|/|&|\bor\b|\band\b)\s*", preference.lower()):
        part = part.strip()
        if not part:
            continue
        key = " ".join(words(part)) or part
        out |= set(_GROUPS.get(part, _GROUPS.get(key, (key.replace("shrimp", "shrimp"),))))
    return out


def has_protein(ingredient_names: list[str], preference: str) -> bool:
    """Whether the recipe contains the preferred protein (or any member of a group such as "seafood") as an
    ingredient of its own: not as a stock, sauce or seasoning."""
    members = _members(preference)
    for name in ingredient_names:
        ws = words(name)
        if set(ws) & _FLAVOURING:
            continue
        if any(w in members for w in ws):
            return True
    return False
