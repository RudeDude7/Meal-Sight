"""What a unit word IS: one table, one singulariser, used by the recipe parser, the pantry's amount
conversion, the cook's comparison of units, the indivisible-item rule and the weight lookup.

Before this there were four places that decided it, each with its own idea of a plural. The
comparison stripped a trailing "s" ("glasses" -> "glass" by a special case, "glass" -> "glas",
"boxes" -> "boxe", "bunches" -> "bunche"), the amount conversion had its own alias list and its own
strip, and a pantry row typed by hand ("2 bunches", "500 grams", "Tablespoon") could not be compared
with the unit the parser had already made of a recipe line. Recipes arrive already canonical (the
parser resolved them); only the free-typed side ever met the gaps.

WHAT A WORD IS lives here. What it WEIGHS lives in pantry.amounts (factors, keyed by the canonical
names below), and what it is worth to a comparison (a tin is a can, "each" is a plain count) is data
here too, not code scattered through the callers. Plurals are not listed: `singularize_word`
(mealsight.matching.normalize, the singulariser ingredient names already use) handles -s, -es, -ies,
-ves and words that really end in s.
"""

from __future__ import annotations

from mealsight.matching.normalize import singularize_word

# Alias -> canonical unit. The parser reads recipe text with this (longest alias first);
# `canonical_unit` reads a typed word with it. Add a spelling here and every caller knows it.
UNIT_ALIASES: list[tuple[str, str]] = [
    ("tablespoons", "tbsp"),
    ("tablespoon", "tbsp"),
    ("tbsp", "tbsp"),
    ("tbsps", "tbsp"),
    # TheMealDB's own abbreviations: "3 tbs" (210 lines), "2 tblsp" (40), "1 tbls" (18). One spelling each
    # of the same measure; before they were listed these lines parsed with no unit and read as bare counts.
    ("tblsp", "tbsp"),
    ("tbls", "tbsp"),
    ("tbs", "tbsp"),
    ("teaspoons", "tsp"),
    ("teaspoon", "tsp"),
    ("tsp", "tsp"),
    ("tsps", "tsp"),
    ("kilograms", "kg"),
    ("kilogram", "kg"),
    ("kg", "kg"),
    ("grams", "g"),
    ("gram", "g"),
    ("g", "g"),
    ("milliliters", "ml"),
    ("millilitres", "ml"),
    ("ml", "ml"),
    ("liters", "l"),
    ("litres", "l"),
    ("liter", "l"),
    ("litre", "l"),
    ("l", "l"),
    ("ounces", "oz"),
    ("ounce", "oz"),
    ("oz", "oz"),
    ("pounds", "lb"),
    ("pound", "lb"),
    ("lbs", "lb"),
    ("lb", "lb"),
    ("cups", "cup"),
    ("cup", "cup"),
    ("cloves", "clove"),
    ("clove", "clove"),
    ("cans", "can"),
    ("can", "can"),
    ("slices", "slice"),
    ("slice", "slice"),
    ("sticks", "stick"),
    ("stick", "stick"),
    ("pinches", "pinch"),
    ("pinch", "pinch"),
    ("dashes", "dash"),
    ("dash", "dash"),
    ("pieces", "piece"),
    ("piece", "piece"),
    ("packets", "packet"),
    ("packet", "packet"),
    # A tin is a can by another name, and a pack a packet. They are kept as written ("1 (400g) tin" is a tin):
    # a line that names its packaging is one whole thing, and cooking will not take a fraction of it.
    ("tins", "tin"),
    ("tin", "tin"),
    ("packs", "packet"),
    ("pack", "packet"),
    ("bunches", "bunch"),
    ("bunch", "bunch"),
    ("handfuls", "handful"),
    ("handful", "handful"),
    # Measures the pantry's conversion table knew and the parser did not, and short plurals the
    # singulariser leaves alone (three letters or fewer): the one table covers both.
    ("cl", "cl"),
    ("dl", "dl"),
    ("fl oz", "fl oz"),
    ("kgs", "kg"),
    ("mls", "ml"),
    ("ozs", "oz"),
    ("fl ozs", "fl oz"),
]

_ALIAS = dict(UNIT_ALIASES)

# A tin is a can: "1 tin" in a recipe and a pantry row counted in cans are the same thing. (The word tin is
# kept as written wherever it is shown; only the comparison folds it.)
COMPARISON_FOLDS: dict[str, str] = {"tin": "can"}

# Units that mean "a number of the thing itself". An absent unit is the same: "3 eggs" has none.
COUNT_WORDS: frozenset[str] = frozenset({"", "count", "each", "piece", "pc", "whole", "unit", "item", "ea"})

COUNT = "count"


def canonical_unit(text: str | None) -> str:
    """The unit a typed or parsed word names: an alias resolved ("Tablespoons" -> "tbsp"), else
    the word singularised ("boxes" -> "box", "bunches" -> "bunch", "loaves" -> "loaf"; "glass", "cress" and
    "citrus" are left alone). Lower-cased, trimmed, never None."""
    cleaned = " ".join((text or "").strip().lower().rstrip(".").split())
    if cleaned in _ALIAS:
        return _ALIAS[cleaned]
    *head, last = cleaned.split(" ") if cleaned else [""]
    singular = " ".join([*head, singularize_word(last)])
    return _ALIAS.get(singular, singular)


def comparison_unit(text: str | None) -> str:
    """What two units are compared as: canonical, a tin folded into a can, plain counts as "count"."""
    unit = canonical_unit(text)
    unit = COMPARISON_FOLDS.get(unit, unit)
    return COUNT if unit in COUNT_WORDS else unit
