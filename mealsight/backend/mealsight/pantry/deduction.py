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
Left out on purpose, pending a decision: "slice" and "stick" (bread, cheese and ham slices; celery and
rosemary sticks), which are borderline. Cloves of garlic deduct exactly.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from mealsight.matching.normalize import normalize_ingredient
from mealsight.pantry.amounts import convert_to_package_unit, unit_kind
from mealsight.pantry.density import DENSITY_G_PER_ML
from mealsight.pantry.line_weight import line_weight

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


def _unit_word(unit: str | None) -> str:
    text = (unit or "").strip().lower().rstrip(".")
    return text[:-1] if text.endswith("s") and len(text) > 3 else text


def is_indivisible(canonical: str, raw_name: str, unit: str | None) -> bool:
    """Whether this recipe line is used whole (see the module docstring). A mass or a volume is never whole:
    "1 cup of beaten egg" is a measure of egg, and goes through the density."""
    if unit_kind(unit) is not None:
        return False
    if _unit_word(unit) in INDIVISIBLE_UNITS or canonical in INDIVISIBLE_INGREDIENTS:
        return True
    words = set(normalize_ingredient(raw_name).split()) | set(raw_name.lower().split())
    return "cube" in words and bool(words & _CUBE_OF)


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


def package_draw(
    quantity: float, unit: str | None, canonical: str, package_unit: str, *, text: str = ""
) -> PackageDraw | None:
    """The one conversion of a recipe line into a container's own unit, for the cook and the check before it.

    Exactly, first: a mass or a volume, through the density table (mealsight.pantry.amounts). Failing that,
    for a container tracked in grams, through USDA's food portions (mealsight.pantry.line_weight): exact for a
    measure that is a property of the food, APPROXIMATE for a typical size. None when neither can say."""
    exact = convert_to_package_unit(quantity, unit, package_unit, lambda: DENSITY_G_PER_ML.get(canonical))
    if exact is not None:
        return PackageDraw(exact, False)
    if package_unit != "g":
        return None
    weight = line_weight(quantity, unit, canonical, text=text)
    return None if weight is None else PackageDraw(weight.grams, weight.typical)
