"""How a grocery line's quantities read to a person standing in a shop.

The aggregation keeps one total per unit, and that stays exactly as it is: "1 cup" and "200 g" of the same
ingredient are two correct numbers. This module only decides how to SAY them. It never changes a quantity.

How a line is described, in order:
  1. Mass and volume together ("1 cup" + "200 g") are combined into one weight when the ingredient has a known
     density (mealsight/pantry/density.py, the same table the container work uses): "340 g butter (about 1 1/2
     cup)". The volume is kept in brackets so either measure can be shopped by.
  2. A count alone is a count of the thing: "2 potatoes".
  3. One measure alone is that measure, in one unit: "212 g butter". Several units of one kind are added in
     grams or millilitres; a single unit is kept as written ("3 tbsp", "2 lb").
  4. Anything countable is a WHOLE number on a generated line: 0.25 carrot is 1 carrot, 2.5 eggs is 3 eggs,
     because nobody can buy part of one (the recipe keeps its exact amount; only this line rounds up). What is
     measured, in weight or volume, is left as it is: rounding those would need package sizes this project has
     decided not to assume. "Countable" is mealsight.pantry.unit_compat.is_discrete, the same definition the
     cook uses. A line the user typed is shown as they typed it.
  5. Anything else cannot be added, and is not: a weight and a volume with no density reads
     "potato - 200 g plus 1 cup"; a count beside a measure reads "2 potatoes plus 200 g". There is no table of
     what one potato weighs, so a count is never turned into grams.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence

from mealsight.matching.normalize import IRREGULAR_SINGULARS, singularize_word
from mealsight.pantry.amounts import to_package_amount, unit_kind
from mealsight.pantry.count_text import count_text
from mealsight.pantry.density import density_g_per_ml
from mealsight.pantry.unit_compat import is_discrete
from mealsight.units import canonical_unit

_TSP_ML = 4.92892159375
_TBSP_ML = 14.78676478125
_CUP_ML = 236.5882365

# Units that mean "one of the thing" and carry no measure.
_COUNT_UNITS = frozenset({"", "whole", "piece", "count", "each", "large", "medium", "small"})
# Units that are the same word singular and plural.
_INVARIANT = frozenset({"g", "kg", "ml", "l", "oz", "lb", "tsp", "tbsp", "dl", "cl", "fl oz"})
# Words for "one of the thing" that are written the same however many there are ("5 count").
_COUNT_WORD_LABELS = frozenset({"count", "each", "ea", "pc", "whole"})
# Names that are not counted in the plural: "2 garlic", not "2 garlics".
_NO_PLURAL = frozenset(
    {"garlic", "mint", "basil", "parsley", "sage", "thyme", "rosemary", "oregano", "cinnamon", "ginger"}
)
# Nouns that take -es after o.
_O_ES = frozenset({"potato", "tomato", "mango", "mangoes"})


def _number(value: float) -> str:
    if value >= 10:
        return str(int(value + 0.5))  # half up: 12.5 g is 13 g, not banker's 12
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return text or "0"


_FRACTIONS = {0.25: "1/4", 0.5: "1/2", 0.75: "3/4"}


def _fraction(value: float) -> str:
    """A household amount in quarters: 1.75 is "1 3/4", 0.75 is "3/4"."""
    whole = int(value)
    part = _FRACTIONS.get(round(value - whole, 2))
    if part is None:
        return _number(value)
    return f"{whole} {part}" if whole else part


def _plural(word: str, quantity: float) -> str:
    """The word, pluralised when there is more than one of it ("0.5 cup" is not plural). Last word only."""
    if quantity <= 1 or not word:
        return word
    head, _, last = word.rpartition(" ")
    last = _pluralise_word(last)
    return f"{head} {last}" if head else last


_IRREGULAR_PLURALS = {singular: plural for plural, singular in IRREGULAR_SINGULARS.items()}


def _pluralise_word(word: str) -> str:
    if word in _NO_PLURAL:
        return word
    if word in _IRREGULAR_PLURALS:
        return _IRREGULAR_PLURALS[word]
    if word.endswith("s") and not word.endswith("ss"):
        return word  # already plural ("green onions", "chickpeas")
    if word in _O_ES:
        return word + "es"
    if word.endswith(("ss", "x", "ch", "sh")):
        return word + "es"
    if word.endswith("y") and len(word) > 1 and word[-2] not in "aeiou":
        return word[:-1] + "ies"
    return word + "s"


def _unit_word(unit: str, quantity: float) -> str:
    return unit if unit in _INVARIANT else _plural(unit, quantity)


def unit_label(unit: str | None, quantity: float) -> str:
    """A unit word as it reads beside this quantity, however it was typed: "1 bunch", "2 bunches", "1 loaf",
    "2 loaves". The word is made singular with the project's singulariser (mealsight.matching.normalize, the
    one units.py uses) and then pluralised by the one rule above, so a stored "bunches" reads right at 1 and a
    stored "bunch" right at 2. Measures (g, ml, tsp) and plain-count words never change; "glass" and
    "cress" keep their s."""
    text = (unit or "").strip()
    if not text or canonical_unit(text) in _INVARIANT or text.lower() in _COUNT_WORD_LABELS:
        return text
    head, _, last = text.lower().rpartition(" ")
    singular = f"{head} {singularize_word(last)}".strip()
    return _plural(singular, quantity)


def quantity_label(quantity: float | None, unit: str | None) -> str | None:
    """What a pantry row holds as a person says it: "2 bunches", "1 bunch", "4 3/4 tomatoes" (a count reads in
    eighths, like a recipe). None when the quantity is not known."""
    if quantity is None:
        return None
    number = count_text(quantity) if is_discrete(unit) else f"{quantity:.2f}".rstrip("0").rstrip(".")
    word = unit_label(unit, quantity)
    return f"{number} {word}" if word else number


def _metric(amount: float, base: str) -> str:
    if amount >= 1000:
        return f"{_number(amount / 1000)} {'kg' if base == 'g' else 'l'}"
    return f"{_number(amount)} {base}"


def _measure(total: float, base: str, units: set[str], quantity_in_unit: float) -> str:
    """One measure: a single written unit is kept; a mix is added up in g or ml."""
    if len(units) == 1:
        unit = next(iter(units))
        if unit not in {"g", "ml"}:
            return f"{_number(quantity_in_unit)} {_unit_word(unit, quantity_in_unit)}"
    return _metric(total, base)


def _volume_equivalent(ml: float) -> str:
    """'about' a household measure for a volume: quarter cups, half tablespoons, teaspoons."""
    if ml >= _CUP_ML / 4:
        value, unit, step = ml / _CUP_ML, "cup", 0.25
    elif ml >= _TBSP_ML:
        value, unit, step = ml / _TBSP_ML, "tbsp", 0.5
    else:
        value, unit, step = ml / _TSP_ML, "tsp", 0.5
    rounded = round(value / step) * step or step
    return f"{_fraction(rounded)} {_unit_word(unit, rounded)}"


def _whole(quantity: float) -> float:
    """Rounded UP to a whole number of things, never to zero."""
    return float(max(1, math.ceil(quantity - 1e-9)))


def _describe(
    name: str,
    quantities: Sequence[tuple[float | None, str | None]],
    synonyms: Mapping[str, str],
    round_counts: bool = True,
) -> tuple[str, str] | None:
    """(the amount alone, the whole line) for one ingredient, or None when no quantity was stated."""
    mass_g = vol_ml = count = 0.0
    mass_units: set[str] = set()
    vol_units: set[str] = set()
    mass_raw = vol_raw = 0.0  # the quantity in the written unit, used only when there is one unit
    others: dict[str, float] = {}
    seen = False

    for quantity, raw_unit in quantities:
        if quantity is None:
            continue
        seen = True
        unit = (raw_unit or "").strip().lower().rstrip(".")
        kind = unit_kind(unit)
        converted = to_package_amount(quantity, unit) if kind else None
        if kind == "mass" and converted:
            mass_g += converted[0]
            mass_units.add(unit)
            mass_raw += quantity
        elif kind == "volume" and converted:
            vol_ml += converted[0]
            vol_units.add(unit)
            vol_raw += quantity
        elif unit in _COUNT_UNITS:
            count += quantity
        else:
            others[unit] = others.get(unit, 0.0) + quantity
    if not seen:
        return None

    density = density_g_per_ml(name, synonyms) if mass_g and vol_ml else None
    suffix = ""
    pieces: list[str] = []
    if density:
        # One weight, with the volume it came from in brackets.
        total_g = mass_g + vol_ml * density
        pieces.append(_metric(total_g, "g"))
        suffix = f" (about {_volume_equivalent(total_g / density)})"
    else:
        if mass_g:
            pieces.append(_measure(mass_g, "g", mass_units, mass_raw))
        if vol_ml:
            pieces.append(_measure(vol_ml, "ml", vol_units, vol_raw))
    for unit, quantity in others.items():
        whole = _whole(quantity) if round_counts and is_discrete(unit) else quantity
        pieces.append(f"{_number(whole)} {_unit_word(unit, whole)}")

    counted_n = (_whole(count) if round_counts else count) if count else 0.0
    counted = f"{_number(counted_n)} {_plural(name, counted_n)}" if count else ""
    if not pieces:
        return _number(counted_n), counted
    if counted:
        # "2 potatoes plus 200 g": the count already names the thing. In a mix the count keeps its noun in
        # the amount too, because beside "200 g" a bare "2" does not say what is being counted. (Alone, "2"
        # does: the name stands next to it.)
        both = " plus ".join([counted, *pieces])
        return both, both
    if len(pieces) == 1:
        return f"{pieces[0]}{suffix}", f"{pieces[0]} {name}{suffix}"
    joined = " plus ".join(pieces)
    return joined, f"{name} - {joined}"


def describe_quantities(
    name: str,
    quantities: Sequence[tuple[float | None, str | None]],
    synonyms: Mapping[str, str],
    round_counts: bool = True,
) -> str | None:
    """The line text for one ingredient, or None when no quantity was stated (the name then stands alone)."""
    described = _describe(name, quantities, synonyms, round_counts)
    return described[1] if described else None


def describe_amount(
    name: str,
    quantities: Sequence[tuple[float | None, str | None]],
    synonyms: Mapping[str, str],
    round_counts: bool = True,
) -> str | None:
    """The same amount without the name ("5 units", "340 g (about 1 1/2 cup)", "2"), for a page that shows the
    name on its own. None when no quantity was stated."""
    described = _describe(name, quantities, synonyms, round_counts)
    return described[0] if described else None
