"""Whether a recipe's quantity and a pantry row's quantity are counted in the same thing.

Cooking deducts the recipe's amount from the pantry. That is only meaningful when both are in the same unit:
10 eggs minus 2 eggs is right; 2 jars minus 1 cup is a different kind of number, and subtracting it anyway
would silently corrupt the pantry. There is no conversion table in this project (cup to jar has no answer), so
the rule is deliberately narrow: same unit, or both plain counts. Anything else is "not comparable" and the
caller leaves the pantry alone and says so.
"""

from __future__ import annotations

# Units that mean "a number of the thing itself". An absent unit is the same: "3 eggs" has none.
_COUNT_UNITS = frozenset({"", "count", "each", "piece", "pc", "whole", "unit", "item", "ea"})

# Things counted one by one: counts, plus units that are one whole piece of something. A scaled recipe can ask
# for 0.25 tomato. The pantry is a ledger of what you have, so cooking deducts exactly that quarter (and a
# shopping line rounds UP, because nobody can buy a quarter: see pantry/grocery.py).
_DISCRETE_UNITS = frozenset({"clove", "slice", "can", "tin", "stick", "fillet"})

_PLURAL_EXCEPTIONS = {"glasses": "glass", "dashes": "dash"}
# A tin is a can: a recipe that says "1 tin" and a pantry row counted in cans are the same thing.
_SYNONYMS = {"tin": "can"}


def _canonical(unit: str | None) -> str:
    text = (unit or "").strip().lower().rstrip(".")
    if text in _PLURAL_EXCEPTIONS:
        return _PLURAL_EXCEPTIONS[text]
    if text.endswith("s") and len(text) > 3:
        text = text[:-1]
    text = _SYNONYMS.get(text, text)
    return "count" if text in _COUNT_UNITS else text


def units_comparable(recipe_unit: str | None, pantry_unit: str | None) -> bool:
    """True when subtracting a recipe quantity from a pantry quantity is meaningful."""
    return _canonical(recipe_unit) == _canonical(pantry_unit)


# A countable row that falls below this is exhausted and removed. Recipes and the pantry show a count in
# eighths, so anything under half an eighth (1/16) would read as "0": a row nobody can see or use. It also
# sweeps the float dust repeated fractional deduction leaves (0.1 + 0.2 - 0.3).
COUNT_EXHAUSTED_BELOW = 0.0625


def is_discrete(unit: str | None) -> bool:
    """True when a quantity in this unit is counted in whole things (eggs, cloves, slices, cans): the same
    definition the shopping list rounds up on, and the pantry shows as a count in eighths."""
    canonical = _canonical(unit)
    return canonical == "count" or canonical in _DISCRETE_UNITS


# Rows counted one at a time (3 eggs, 6 tomatoes, 2 cloves): "how much is in each" has no answer for them.
# A can, tin or packet is not on this list: those are containers and have a size.
_COUNTED_UNITS = frozenset({"count", "clove", "slice", "stick", "fillet"})


def is_counted(unit: str | None) -> bool:
    """True for a quantity counted one by one, which has no container size to give."""
    return _canonical(unit) in _COUNTED_UNITS
