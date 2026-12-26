"""How much of one thing a pantry row can hold, and the arithmetic that must never write a nonsense number.

THE BOUND: MAX_QUANTITY = 100,000. It applies to a count, to an amount in g or ml, and to a row's total.
Read as grams or millilitres that is 100 kg or 100 L of a single ingredient: more than a home kitchen or a
restaurant walk-in holds of one thing, and anything bigger is a typo (an extra digit, a pasted number). It
is also far below where floating point stops being exact (about 9e15), so sums of bounded values cannot
overflow.

Before this there was no bound at all: 1e308 was accepted, and adding it to itself gave infinity, which the
database kept and the API reported as a null quantity: a row that looked unknown instead of broken.

These functions only DECIDE; the callers raise their own errors (PantryEditError) so each keeps its own
field name and error code.
"""

from __future__ import annotations

import math

MAX_QUANTITY = 100_000.0
# Nobody cooks 999,999 portions. The same ceiling the scaled-recipe and what-if endpoints already use.
MAX_SERVINGS_MADE = 100


def _fmt(value: float) -> str:
    return f"{value:,.0f}" if float(value).is_integer() else f"{value:,.2f}"


def too_large_message(what: str = "Quantity") -> str:
    return (
        f"{what} can be at most {_fmt(MAX_QUANTITY)} (100 kg or 100 L in g or ml). "
        "Use a bigger unit, such as kg or l, or check for an extra digit."
    )


def quantity_problem(value: float, what: str = "Quantity") -> str | None:
    """Why this single value cannot be stored, or None when it can."""
    if not math.isfinite(value):
        return f"{what} must be a real number."
    if value > MAX_QUANTITY:
        return too_large_message(what)
    return None


def total_problem(existing: float | None, added: float | None, what: str = "quantity") -> str | None:
    """Why adding `added` to `existing` would not be a number a row can hold, or None when it would be.

    The arithmetic guard: a sum that is not finite, or is over the bound, is refused with a reason instead of
    being written (and later read back as null)."""
    total = (existing or 0.0) + (added or 0.0)
    if math.isfinite(total) and total <= MAX_QUANTITY:
        return None
    shown = "more than a pantry can hold" if not math.isfinite(total) else _fmt(total)
    held = _fmt(MAX_QUANTITY)
    if what == "quantity":
        return (
            f"Adding {_fmt(added or 0.0)} to the {_fmt(existing or 0.0)} already there would make {shown}, "
            f"over the {held} one row can hold. Check the number, or choose Replace to set it."
        )
    return f"Adding that would make the {what} {shown}, over the {held} one row can hold."
