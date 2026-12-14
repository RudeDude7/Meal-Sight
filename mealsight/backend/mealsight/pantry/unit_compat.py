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

# Things that cannot be used in part and put back: counts, plus units that are one whole piece of something.
# A scaled recipe can ask for 0.5 egg; the pantry loses a whole egg.
_DISCRETE_UNITS = frozenset({"clove", "slice", "can", "stick", "fillet"})

_PLURAL_EXCEPTIONS = {"glasses": "glass", "dashes": "dash"}


def _canonical(unit: str | None) -> str:
    text = (unit or "").strip().lower().rstrip(".")
    if text in _PLURAL_EXCEPTIONS:
        return _PLURAL_EXCEPTIONS[text]
    if text.endswith("s") and len(text) > 3:
        text = text[:-1]
    return "count" if text in _COUNT_UNITS else text


def units_comparable(recipe_unit: str | None, pantry_unit: str | None) -> bool:
    """True when subtracting a recipe quantity from a pantry quantity is meaningful."""
    return _canonical(recipe_unit) == _canonical(pantry_unit)


def is_discrete(unit: str | None) -> bool:
    """True when a quantity in this unit is a whole number of things (eggs, cloves, slices, cans), so using
    part of one still uses up one."""
    canonical = _canonical(unit)
    return canonical == "count" or canonical in _DISCRETE_UNITS
