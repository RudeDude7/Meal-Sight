"""Ingredients a kitchen is assumed to have: on hand when matching, and never something to buy.

A recipe lists water as a line and a pantry has no row for it. Left alone, the matcher reports water missing,
which lowers the score, counts toward the gap rule and can stop a recipe being cookable for want of tap water.
So `match_recipe` treats these lines as matched (the recipe still lists them; only the shopping is
hidden), and the same `assumed_available` tag, from this one definition, keeps them off the shopping list
and the "missing" list (KNOWN_ISSUES.md #11).

Kept to tap water and ice. Salt, pepper and oil are real grocery items that run out, so they are not here, and
neither is anything bought as a product (sparkling, mineral, spring, soda or bottled water, rose or coconut
water).
"""

from __future__ import annotations

from mealsight.matching.normalize import normalize_ingredient

# Canonical forms, as normalize_ingredient writes them: it already folds "cold", "warm" and "hot" water into
# "water" and "ice cubes" into "ice cube", so only the variants it leaves apart are listed.
ASSUMED_AVAILABLE: frozenset[str] = frozenset(
    {"water", "tap water", "boiling water", "ice", "ice water", "ice cube"}
)


# Words the normaliser DROPS ("bottled water" becomes "water"), though they name something bought.
_PURCHASED_WORDS: frozenset[str] = frozenset({"bottled"})


def is_assumed_available(name: str) -> bool:
    """True for a name that is, once normalised, exactly one of ASSUMED_AVAILABLE ("rose water" is not, and a
    purchased water the normaliser would fold into plain water, "bottled water", is not either)."""
    if _PURCHASED_WORDS & set(name.lower().replace(",", " ").split()):
        return False
    return normalize_ingredient(name) in ASSUMED_AVAILABLE
