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
# A fraction of a unit below which a container counts as used up (float noise from repeated subtraction).
EMPTY_EPSILON = 1e-6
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
    return math.ceil(remaining / package_amount - EMPTY_EPSILON)


def fullness(remaining: float | None, package_amount: float | None, containers: float | None) -> float | None:
    """What fraction of the containers on hand is still full, 0 to 1; None when no amount is tracked."""
    if remaining is None or not package_amount or not containers:
        return None
    return max(0.0, min(1.0, remaining / (package_amount * containers)))
