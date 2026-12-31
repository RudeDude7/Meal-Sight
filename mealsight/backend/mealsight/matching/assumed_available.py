"""Ingredients a kitchen is assumed to have: on hand when matching, and never something to buy.

TWO SETS, for two different assumptions.

ASSUMED_AVAILABLE is tap water and ice: they are not a purchase at all, so they are matched, hidden from the
shopping list and never mentioned.

ASSUMED_STAPLES is salt, pepper and cooking oils: matched too, because a recipe blocked only by salt is not
blocked, and a photo of a fridge shelf holds none of them. They ARE real grocery items that run out, so
unlike water they are not hidden: a recipe that leans on one says so ("Check you have: salt, oil") and the
match records which lines it assumed (`assumed_staples`). Only seasonings and cooking fats that never define a
dish are here. Flour, sugar, butter, baking powder and the spices are NOT: a flour dough is its flour, so
assuming it would call a recipe cookable that is not, and a wrong "you can cook this" is worse than a missing
one. (This reverses an earlier version of this note, which kept salt, pepper and oil out entirely; a measured
fridge photo then matched only 0 to 2 of 250 recipes, and the blocked ones were often blocked by oil.)

A recipe lists water as a line and a pantry has no row for it. Left alone, the matcher reports water missing,
which lowers the score, counts toward the gap rule and can stop a recipe being cookable for want of tap water.
So `match_recipe` treats these lines as matched (the recipe still lists them), and the same
`assumed_available` tag, from this one definition, keeps water off the shopping list and the "missing" list
(KNOWN_ISSUES.md #11).

Neither set holds anything bought as a product (sparkling, mineral, spring, soda or bottled water, rose or
coconut water) or a flavouring oil (sesame, truffle, peanut).
"""

from __future__ import annotations

from mealsight.matching.normalize import normalize_ingredient

# Canonical forms, as normalize_ingredient writes them: it already folds "cold", "warm" and "hot" water into
# "water" and "ice cubes" into "ice cube", so only the variants it leaves apart are listed.
ASSUMED_AVAILABLE: frozenset[str] = frozenset(
    {"water", "tap water", "boiling water", "ice", "ice water", "ice cube"}
)


# Seasonings and cooking fats, as normalize_ingredient writes them. Exact matches only: "sesame seed oil",
# "truffle oil" and "salt cod" are ingredients, not staples.
ASSUMED_STAPLES: frozenset[str] = frozenset(
    {
        "salt",
        "sea salt",
        "kosher salt",
        "table salt",
        "pepper",
        "black pepper",
        "white pepper",
        "oil",
        "cooking oil",
        "olive oil",
        "extra virgin olive oil",
        "vegetable oil",
        "sunflower oil",
        "rapeseed oil",
        "canola oil",
    }
)


# Words the normaliser DROPS ("bottled water" becomes "water"), though they name something bought.
_PURCHASED_WORDS: frozenset[str] = frozenset({"bottled"})


def is_assumed_available(name: str) -> bool:
    """True for a name that is, once normalised, exactly one of ASSUMED_AVAILABLE ("rose water" is not, and a
    purchased water the normaliser would fold into plain water, "bottled water", is not either)."""
    if _PURCHASED_WORDS & set(name.lower().replace(",", " ").split()):
        return False
    return normalize_ingredient(name) in ASSUMED_AVAILABLE


def is_assumed_staple(name: str) -> bool:
    """True for salt, pepper or a plain cooking oil (normalises to exactly one of ASSUMED_STAPLES)."""
    return normalize_ingredient(name) in ASSUMED_STAPLES
