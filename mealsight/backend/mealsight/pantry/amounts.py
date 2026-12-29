"""Real amounts for packaged items: units, conversion, and the container-count rule.

A pantry row can carry package_amount (the size of ONE container), package_unit ('g' or 'ml') and
remaining_amount (what is left across ALL containers). Rows with none of the three have no amount and are
handled exactly as they always were. `quantity` and `unit` keep their old meaning (how many containers, and of
what); while an amount is tracked, quantity is the container count implied by what is left:

    quantity = ceil(remaining_amount / package_amount)

so "1 jar, 450 g" drawn down to 322 g is still 1 jar, 2 jars (900 g) drawn to 772 g are still 2, and the
count only drops when a container's worth has actually gone. Adding a container adds one to quantity and
package_amount to remaining_amount.

Conversion. Mass units convert to grams and volume units to millilitres with fixed factors. Going between
mass and volume needs the ingredient's density (mealsight/pantry/density.py); an ingredient without a known
density does not convert, and the caller says so instead of guessing.
"""

from __future__ import annotations

import math
from collections.abc import Callable

# Grams per unit.
_MASS_G = {
    "g": 1.0,
    "gram": 1.0,
    "kg": 1000.0,
    "kilogram": 1000.0,
    "oz": 28.349523125,
    "ounce": 28.349523125,
    "lb": 453.59237,
    "pound": 453.59237,
}
# Millilitres per unit (US customary measures: the recipe corpus is written in them).
_VOLUME_ML = {
    "ml": 1.0,
    "millilitre": 1.0,
    "milliliter": 1.0,
    "cl": 10.0,
    "dl": 100.0,
    "l": 1000.0,
    "litre": 1000.0,
    "liter": 1000.0,
    "tsp": 4.92892159375,
    "teaspoon": 4.92892159375,
    "tbsp": 14.78676478125,
    "tablespoon": 14.78676478125,
    "cup": 236.5882365,
    "fl oz": 29.5735295625,
}

PACKAGE_UNITS = ("g", "ml")
# WHAT IS LEFT IS KEPT ON A 0.01 GRID. remaining_amount is always grams or millilitres (PACKAGE_UNITS: a typed
# kg, lb, oz or litre is converted on the way in and refused as a stored unit), so a hundredth is 0.01 g,
# below any kitchen scale. It is also the grid every deduction already uses (the cook rounds each draw to 2
# places), so snapping what is left to it makes every stored value the exact decimal result and nothing can
# accumulate: float dust (2715.6400000000003) is gone, and there is no drift because each step lands on the
# same grid the draws are on. A coarser grid (0.1) would lose up to 0.05 g per small draw, which does drift.
AMOUNT_DECIMALS = 2
AMOUNT_GRID = 0.01
# Less than half a grid step is nothing left: a remainder that snaps to 0, and the tolerance every comparison
# of an amount with a container (is it full, is it empty, how many containers are in play) uses.
EMPTY_EPSILON = AMOUNT_GRID / 2 + 1e-9


def snap_amount(value: float) -> float:
    """An amount left, in g or ml, on the 0.01 grid (the one place amounts are rounded for storage)."""
    return round(value, AMOUNT_DECIMALS) + 0.0  # + 0.0: never -0.0


# A container this empty counts as running low. It is the level at which the fullness bar used to turn red
# (the bar now blends, but its red end is this low end), and the Grocery list offers to re-buy at the same
# point so the two never disagree. The web app's LOW_FULLNESS (src/lib/packageAmount.ts) is the same number.
LOW_FULLNESS = 0.15


def _clean(unit: str | None) -> str:
    text = (unit or "").strip().lower().rstrip(".")
    if text.endswith("s") and text[:-1] in {**_MASS_G, **_VOLUME_ML} and len(text) > 2:
        text = text[:-1]
    return text


def unit_kind(unit: str | None) -> str | None:
    """'mass', 'volume', or None for anything else (a clove, a pinch, a can, a missing unit)."""
    cleaned = _clean(unit)
    if cleaned in _MASS_G:
        return "mass"
    if cleaned in _VOLUME_ML:
        return "volume"
    return None


def to_package_amount(amount: float, unit: str | None) -> tuple[float, str] | None:
    """A typed amount in any mass or volume unit as (amount in g or ml, 'g' or 'ml'); None for other units."""
    cleaned = _clean(unit)
    if cleaned in _MASS_G:
        return amount * _MASS_G[cleaned], "g"
    if cleaned in _VOLUME_ML:
        return amount * _VOLUME_ML[cleaned], "ml"
    return None


def convert_to_package_unit(
    quantity: float,
    unit: str | None,
    package_unit: str,
    density_g_per_ml: Callable[[], float | None],
) -> float | None:
    """A recipe quantity in the package unit (g or ml), or None when that cannot be done honestly.

    Same kind (mass to g, volume to ml) needs no density. Mass to ml or volume to g calls density_g_per_ml(),
    which returns None for an ingredient with no known density.
    """
    base = to_package_amount(quantity, unit)
    if base is None:
        return None
    amount, base_unit = base
    if base_unit == package_unit:
        return amount
    density = density_g_per_ml()
    if density is None or density <= 0:
        return None
    return amount / density if base_unit == "g" else amount * density  # g -> ml, or ml -> g


def container_count(remaining: float, package_amount: float) -> int:
    """How many containers are still in play: one for any amount left in a container, never fewer than 0."""
    if remaining <= EMPTY_EPSILON or package_amount <= 0:
        return 0
    return math.ceil((remaining - EMPTY_EPSILON) / package_amount)


def fullness(remaining: float | None, package_amount: float | None, containers: float | None) -> float | None:
    """What fraction of the containers on hand is still full, 0 to 1; None when no amount is tracked."""
    if remaining is None or not package_amount or not containers:
        return None
    return max(0.0, min(1.0, remaining / (package_amount * containers)))
