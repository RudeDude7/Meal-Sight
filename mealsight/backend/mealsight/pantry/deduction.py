"""How much of a pantry row a recipe line uses up: ONE definition, for the cook and for the check before it.

The cook takes this amount off the pantry. The sufficiency check (and, through it, the cross-day ledger of a
meal plan) asks whether the pantry holds it. If those two worked the amount out separately, a line shown
as "enough" could come up short at the stove, so both call amount_to_deduct and nothing else decides it.

DIVISIBLE AND NOT. Most things can be used in part: a quarter of a tomato, half an onion, a third of a
pepper, and the pantry is a ledger, so exactly that much comes off. An egg is not cracked in half and the
other half put back, and a tin is opened whole: those round UP to a whole one. Which is which is decided by
WHAT IT IS, not by the unit it is counted in (a tomato and an egg are both a "count"):
  - by ingredient (canonical name): the egg family;
  - by the raw name, where the synonym table has folded the difference away: a stock CUBE is canonical
    "chicken stock", the same name as the litre of stock, so only the written name tells them apart;
  - by packaging unit: a can, tin, packet or sachet is used whole whatever is in it ("1 can of tomatoes" is
    indivisible although "2 tomatoes" is not).
Left out on purpose, and the question was settled (2026-12-29: the set was reviewed and kept as it is):
"clove", "slice" and "stick" (bread, cheese and ham slices; celery and rosemary sticks) are not in it,
because half a clove or half a slice keeps and is used up exactly. Cloves of garlic deduct exactly.

WHAT A COOK TAKES OFF A CONTAINER. A row with a container amount ("1 jar, 450 g") is drawn down in g or ml,
and package_draw is the one conversion of a recipe line into that unit, for the cook and for the check
before it, tried in this order: the weight the line states for itself ("1 (400g) tin" against a row tracked
in 400 g tins; stated weights come first because measured beats assumed); then an exact conversion of a mass
or a volume through the density table; then, for a container tracked in grams, pantry.line_weight (the
sourced volume weights and USDA measures, exact when the measure is a property of the food, and USDA
typical sizes, which are APPROXIMATE and reported as "about"). It returns None when none can say, and the
cook leaves the amount alone and says so (and, when the other unit would convert, which one: a size in ml
for a line in tsp).
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from mealsight.matching.normalize import normalize_ingredient
from mealsight.pantry.amounts import convert_to_package_unit, unit_kind
from mealsight.pantry.density import DENSITY_G_PER_ML
from mealsight.pantry.line_weight import line_weight
from mealsight.units import canonical_unit

# Canonical names (what normalize_ingredient and the synonym table make of a name) that are used whole.
INDIVISIBLE_INGREDIENTS = frozenset({"egg", "free range egg", "egg yolk", "egg white"})

# Units that name a package: opened whole, whatever it holds.
INDIVISIBLE_UNITS = frozenset({"can", "tin", "packet", "sachet"})

_CUBE_OF = frozenset({"stock", "bouillon"})


def scale_factor(servings: int, servings_base: int | float | None) -> float:
    """What the deduction multiplies a recipe's quantities by: servings made over the recipe's base."""
    base = servings_base or servings
    return servings / base if base else 1.0


def scaled_quantity(quantity: float, factor: float) -> float:
    """A recipe quantity at the chosen servings: exactly, to four places."""
    return round(quantity * factor, 4)


def is_indivisible(canonical: str, raw_name: str, unit: str | None) -> bool:
    """Whether this recipe line is used whole (see the module docstring). A mass or a volume is never whole:
    "1 cup of beaten egg" is a measure of egg, and goes through the density."""
    if unit_kind(unit) is not None:
        return False
    if canonical_unit(unit) in INDIVISIBLE_UNITS or canonical in INDIVISIBLE_INGREDIENTS:
        return True
    words = set(normalize_ingredient(raw_name).split()) | set(raw_name.lower().split())
    return "cube" in words and bool(words & _CUBE_OF)


def whole_only_problem(
    quantity: float | None, *, canonical: str, raw_name: str, unit: str | None
) -> str | None:
    """Why this quantity cannot be stored, when the item is indivisible and the quantity is not whole.

    The creation side of the rule amount_to_deduct applies to a cook: an egg is used whole, so a pantry that
    holds 1.5 eggs (or a list that asks for them) contradicts what cooking will do with them. Divisible things
    (a tomato, a clove) keep their fractions: the cook takes exactly a quarter of them, and so may the row.
    One set, one definition: `is_indivisible`."""
    if quantity is None or abs(quantity - round(quantity)) < 1e-9:
        return None
    if not is_indivisible(canonical, raw_name, unit):
        return None
    shown = f"{quantity:g}"
    packaging = canonical_unit(unit) in INDIVISIBLE_UNITS
    what = f"a {canonical_unit(unit)}" if packaging else (raw_name.strip().lower() or canonical)
    verb = "are" if what.endswith("s") else "is"
    return (
        f"{what[:1].upper()}{what[1:]} {verb} used whole and never split, so the quantity must be a whole "
        f"number (not {shown})."
    )


@dataclass(frozen=True)
class AmountToDeduct:
    """What one line asks of the pantry. `exact` is what the recipe says at these servings; `amount` is what
    comes off (the same, or the next whole number up for something not divided)."""

    exact: float
    amount: float

    @property
    def rounded_up(self) -> bool:
        return self.amount > self.exact + 1e-9


def amount_to_deduct(
    quantity: float, factor: float, *, canonical: str, raw_name: str, unit: str | None
) -> AmountToDeduct:
    exact = scaled_quantity(quantity, factor)
    if is_indivisible(canonical, raw_name, unit):
        return AmountToDeduct(exact, float(math.ceil(round(exact, 6))))
    return AmountToDeduct(exact, exact)


@dataclass(frozen=True)
class PackageDraw:
    """How much of a tracked container (grams or millilitres) a line takes. `approximate` is True when the
    figure rests on a typical size (one onion, a cup of chopped carrot), not on a measure the recipe gave."""

    amount: float
    approximate: bool


# A line's own statement of what it weighs: (the amount, its unit, the line's quantity that amount is for).
Stated = tuple[float, str, float]


def stated_of(line: Mapping[str, Any]) -> Stated | None:
    """What a recipe line says its quantity weighs ("1 (400g) tin": 400 g for 1), or None."""
    amount, unit, quantity = line.get("stated_amount"), line.get("stated_unit"), line.get("quantity")
    if isinstance(amount, int | float) and isinstance(quantity, int | float) and unit and quantity > 0:
        return float(amount), str(unit), float(quantity)
    return None


def package_draw(
    quantity: float,
    unit: str | None,
    canonical: str,
    package_unit: str,
    *,
    text: str = "",
    stated: Stated | None = None,
) -> PackageDraw | None:
    """The one conversion of a recipe line into a container's own unit, for the cook and the check before it.

    First, what the line says it weighs, when it is a count or a can, tin or packet ("1 (400g) tin" against a
    row tracked in 400 g tins): measured beats assumed, and the same rule nutrition follows. `quantity` is
    what is being taken (at the cook's servings), `stated` is for the line's own quantity, so the weight
    scales with it.

    Then exactly: a mass or a volume, through the density table (mealsight.pantry.amounts). Failing that,
    for a container tracked in grams, through USDA's food portions (mealsight.pantry.line_weight): exact for a
    measure that is a property of the food, APPROXIMATE for a typical size. None when none can say."""
    if stated is not None and (unit is None or canonical_unit(unit) in INDIVISIBLE_UNITS):
        stated_amount, stated_unit, stated_for = stated
        drawn = convert_to_package_unit(
            quantity * stated_amount / stated_for,
            stated_unit,
            package_unit,
            lambda: DENSITY_G_PER_ML.get(canonical),
        )
        if drawn is not None:
            return PackageDraw(drawn, False)
    exact = convert_to_package_unit(quantity, unit, package_unit, lambda: DENSITY_G_PER_ML.get(canonical))
    if exact is not None:
        return PackageDraw(exact, False)
    if package_unit != "g":
        return None
    weight = line_weight(quantity, unit, canonical, text=text)
    return None if weight is None else PackageDraw(weight.grams, weight.typical)


# Containers that hold liquids: the size of one is more likely in ml than in g.
LIQUID_CONTAINERS = frozenset({"bottle", "carton", "jug", "pint", "l"})


def size_units_that_would_work(
    pantry_item: Mapping[str, Any],
    amount: float,
    recipe_ingredient: Mapping[str, Any],
    canonical: str,
    stated: Stated | None,
) -> tuple[str, list[str]] | None:
    """(the unit to suggest, every unit that would work), each "g" or "ml", when giving this row a container
    amount would let the line come off it; None when it would not.

    A row with no amount, a quantity and an id can be asked for one. It is only worth asking when the recipe's
    amount can be turned into that unit (flour in cups needs a density; "1 tin" needs its stated weight),
    otherwise the answer would just move the line from "no size" to "cannot convert". When both would do, the
    container decides: a bottle or a carton is read in ml, a bag or a jar in g."""
    if pantry_item.get("package_amount") is not None or pantry_item.get("quantity") is None:
        return None
    if pantry_item.get("id") is None:
        return None
    text = f"{recipe_ingredient['name']} {recipe_ingredient.get('raw_measure') or ''}"
    works = [
        unit
        for unit in ("g", "ml")
        if package_draw(amount, recipe_ingredient.get("unit"), canonical, unit, text=text, stated=stated)
        is not None
    ]
    if not works:
        return None
    if len(works) == 2 and canonical_unit(str(pantry_item.get("unit") or "")) in LIQUID_CONTAINERS:
        return "ml", works
    return works[0], works
