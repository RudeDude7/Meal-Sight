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
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from mealsight.units import canonical_unit

# What each unit WEIGHS, keyed by canonical unit name (mealsight.units says what a word IS: "grams", "Ounces"
# and "lbs" are resolved before they reach this table).
MASS_G = {"g": 1.0, "kg": 1000.0, "oz": 28.349523125, "lb": 453.59237}
# Millilitres per unit (US customary measures: the recipe corpus is written in them).
VOLUME_ML = {
    "ml": 1.0,
    "cl": 10.0,
    "dl": 100.0,
    "l": 1000.0,
    "tsp": 4.92892159375,
    "tbsp": 14.78676478125,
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


def unit_kind(unit: str | None) -> str | None:
    """'mass', 'volume', or None for anything else (a clove, a pinch, a can, a missing unit)."""
    cleaned = canonical_unit(unit)
    if cleaned in MASS_G:
        return "mass"
    if cleaned in VOLUME_ML:
        return "volume"
    return None


def to_package_amount(amount: float, unit: str | None) -> tuple[float, str] | None:
    """A typed amount in any mass or volume unit as (amount in g or ml, 'g' or 'ml'); None for other units."""
    cleaned = canonical_unit(unit)
    if cleaned in MASS_G:
        return amount * MASS_G[cleaned], "g"
    if cleaned in VOLUME_ML:
        return amount * VOLUME_ML[cleaned], "ml"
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


class IncoherentAmounts(ValueError):
    """The amount columns of a pantry row are malformed or disagree. Raised by settle_amounts, before
    anything is written: a row that cannot be stored coherently is refused, not stored and repaired
    later."""


@dataclass(frozen=True)
class RowAmounts:
    """What a pantry row's quantity and amount columns hold, as settle_amounts decided them."""

    quantity: float | None
    package_amount: float | None
    package_unit: str | None
    remaining_amount: float | None
    sizes_differ: int | None


def settle_amounts(
    *,
    quantity: float | None,
    package_amount: float | None,
    package_unit: str | None,
    remaining_amount: float | None,
    sizes_differ: object = None,
) -> RowAmounts:
    """THE rule for a pantry row's amount columns, and the only place that applies it: every write to
    quantity, package_amount, package_unit, remaining_amount or sizes_differ settles its result here
    first.

    An UNTRACKED row (no size, no unit, nothing left) keeps its `quantity` as given: a number above
    0, or None for "I don't know", and None stays None. It carries no size and cannot "differ" in
    size.

    A TRACKED row has all three of package_amount (above 0), package_unit (g or ml) and
    remaining_amount (what is left, kept on the 0.01 grid, above nothing: a row with nothing left is
    deleted, never stored). Its quantity is DERIVED, never taken from the caller: ceil(remaining /
    package), so half a jar is still one jar and the count only drops when a container's worth has
    gone. Whatever quantity the caller computed is ignored. `sizes_differ` is kept only while
    tracked (1, or None).

    Raises IncoherentAmounts for anything else (some of the three but not all, a unit that is not g
    or ml, a size or an amount that is not above 0, a quantity of 0 or less, or a tracked row with
    nothing left).
    """
    given = (package_amount, package_unit, remaining_amount)
    if all(value is None for value in given):
        if quantity is not None and not (math.isfinite(quantity) and quantity > 0):
            raise IncoherentAmounts("A quantity is above 0, or unknown (None); 0 is not a quantity.")
        return RowAmounts(quantity, None, None, None, None)
    if any(value is None for value in given):
        raise IncoherentAmounts(
            "An amount needs a size, a unit (g or ml) and what is left, all three or none."
        )
    assert package_amount is not None and package_unit is not None and remaining_amount is not None
    if package_unit not in PACKAGE_UNITS:
        raise IncoherentAmounts(f"An amount is in g or ml, not {package_unit!r}.")
    if not math.isfinite(package_amount) or package_amount <= 0:
        raise IncoherentAmounts("A container size must be above 0.")
    if not math.isfinite(remaining_amount):
        raise IncoherentAmounts("What is left must be a number.")
    remaining = snap_amount(remaining_amount)
    if remaining <= EMPTY_EPSILON:
        raise IncoherentAmounts("Nothing is left, so the row is used up: delete it instead of storing it.")
    return RowAmounts(
        float(container_count(remaining, package_amount)),
        float(package_amount),
        package_unit,
        remaining,
        1 if sizes_differ else None,
    )


def amounts_problems(row: Mapping[str, Any]) -> list[str]:
    """What is wrong with an already stored row, in words (empty when it holds the rule): the stored
    columns compared with what settle_amounts would have made of them. For tests and the data check, never
    for writes."""
    try:
        settled = settle_amounts(
            quantity=row["quantity"],
            package_amount=row["package_amount"],
            package_unit=row["package_unit"],
            remaining_amount=row["remaining_amount"],
            sizes_differ=row["sizes_differ"],
        )
    except IncoherentAmounts as exc:
        return [str(exc)]
    problems: list[str] = []
    if settled.package_amount is not None:
        if row["quantity"] is None or abs(float(row["quantity"]) - float(settled.quantity or 0)) > 1e-9:
            problems.append(f"quantity {row['quantity']} is not the {settled.quantity:g} containers it holds")
        if abs(float(row["remaining_amount"]) - float(settled.remaining_amount or 0)) > 1e-9:
            problems.append("what is left is not on the 0.01 grid")
    if row["sizes_differ"] not in (None, 0, 1) or (row["sizes_differ"] and settled.package_amount is None):
        problems.append("sizes_differ is set on a row with no amount, or is not 0, 1 or NULL")
    return problems


def fullness(remaining: float | None, package_amount: float | None, containers: float | None) -> float | None:
    """What fraction of the containers on hand is still full, 0 to 1; None when no amount is tracked."""
    if remaining is None or not package_amount or not containers:
        return None
    return max(0.0, min(1.0, remaining / (package_amount * containers)))
