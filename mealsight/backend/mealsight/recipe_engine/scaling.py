"""scale_recipe — adjusts ingredient quantities (and, past a threshold,
cook time) from a recipe's base serving count to a target serving count.

Deterministic, no LLM calls. The three rules that matter here:

  1. Quantities are always presented as human-readable measurements
     ("1/4 cup"), never raw decimals ("0.25 cups").
  2. Countable units (a clove of garlic, a can of tomatoes) round to a
     whole number, minimum 1 — you can't buy 0.375 cloves of garlic, and
     scaling down should never make a real ingredient disappear.
  3. To-taste and dash-style quantities (dash, pinch, handful, splash, or
     no quantity at all) are left alone; there is nothing to scale.
  4. A measure scaled too small for its unit steps DOWN the unit instead
     of rounding to zero (1/16 cup becomes "1 tbsp", 1/32 cup becomes
     "1/2 tsp" territory), and where even the smallest unit leaves a
     negligible amount it says so in words ("1 pinch"). A required
     ingredient is never shown as "0". This is the mirror of the grocery
     list rounding countable things UP: nobody buys a quarter carrot, and
     nobody measures out 0 cups of oil.
"""

from __future__ import annotations

from fractions import Fraction

from mealsight.db.connection import Database
from mealsight.recipe_engine.models import ScaledIngredient, ScaledRecipe
from mealsight.recipe_engine.search import get_recipe
from mealsight.utils.plurals import name_label, unit_label

# Units that name a continuous, divisible measure — halving or doubling
# them produces another perfectly sensible measurement.
MEASURABLE_UNITS: frozenset[str] = frozenset({"tbsp", "tsp", "kg", "g", "ml", "l", "oz", "lb", "cup"})

# Units that name discrete, countable items — these round to a whole
# number after scaling, never a fraction of one.
COUNT_WORD_UNITS: frozenset[str] = frozenset({"count", "each", "whole", "piece"})
COUNTABLE_UNITS: frozenset[str] = frozenset(
    {"clove", "can", "tin", "slice", "stick", "piece", "packet", "bunch"}
)

# Left unscaled entirely: a "dash" or "pinch" is inherently a rough,
# to-taste amount, not a precise quantity meant to be multiplied.
NON_SCALING_UNITS: frozenset[str] = frozenset({"dash", "pinch", "handful", "splash"})

_FRACTION_DENOMINATOR_LIMIT = 8

# The next unit down for a measure too small to read in its own unit: unit -> (the smaller unit, how many of
# it make one of this unit, and below how many of THIS unit to step down). 1 cup is 16 tbsp, 1 tbsp is 3 tsp,
# 1 l is 1000 ml, 1 kg is 1000 g, 1 lb is 16 oz, 1 oz is 28.35 g. A quarter of a cup is the smallest cup
# measure people use ("1/8 cup" reads as 2 tbsp); under a tablespoon is teaspoons ("1/2 tbsp" reads as 1 1/2
# tsp).
_STEP_DOWN: dict[str, tuple[str, float, float]] = {
    "cup": ("tbsp", 16.0, 0.25),
    "tbsp": ("tsp", 3.0, 1.0),
    "l": ("ml", 1000.0, 0.25),
    "kg": ("g", 1000.0, 0.25),
    "lb": ("oz", 16.0, 0.25),
    # Under an eighth of an ounce (3.5 g) is grams; 1/16 oz is about 2 g, which is not a pinch.
    "oz": ("g", 28.3495, 0.125),
}

# The smallest unit of each ladder, and below how much of it to stop giving a number and say so in words:
# unit -> (the smallest amount worth writing, the word for less than that). 1/16 tsp is the classic pinch.
_NEGLIGIBLE: dict[str, tuple[float, str]] = {
    "tsp": (0.125, "pinch"),
    "g": (0.5, "pinch"),
    "ml": (0.5, "dash"),
}

# Cook time is only adjusted outside this scale-factor band — see
# _adjust_cook_time's docstring for why, and how.
_COOK_TIME_ADJUSTMENT_HIGH = 2.0
_COOK_TIME_ADJUSTMENT_LOW = 0.5


def _numeric(display: str | None) -> float | None:
    """The number in a quantity_display ("2", "1/4", "1 1/2", "1.5"), or None when it is not one."""
    if not display:
        return None
    try:
        return float(sum(Fraction(part) for part in display.split()))
    except (ValueError, ZeroDivisionError):
        return None


def _agree(name: str, unit: str | None, display: str | None) -> tuple[str | None, str]:
    """(unit_text, name_text): the unit and a counted name made to agree with the quantity. A name is only
    counted when there is no measure beside it ("2 eggs"; "2 cups flour" leaves "flour" alone)."""
    quantity = _numeric(display)
    if quantity is None:
        return unit, name
    unit_text = unit_label(unit, quantity) if unit else None
    counted = not unit or unit in COUNT_WORD_UNITS
    return unit_text, name_label(name, quantity) if counted else name


def _format_quantity(value: float) -> str:
    """Formats a scaled quantity as a human-readable mixed fraction
    ("1 1/2", "1/4", "2"), snapping to the nearest common cooking
    fraction (eighths or coarser) rather than showing a raw decimal."""
    fraction = Fraction(value).limit_denominator(_FRACTION_DENOMINATOR_LIMIT)
    whole, remainder_numerator = divmod(fraction.numerator, fraction.denominator)
    if remainder_numerator == 0:
        return str(whole)
    if whole == 0:
        return f"{remainder_numerator}/{fraction.denominator}"
    return f"{whole} {remainder_numerator}/{fraction.denominator}"


def _format_eighths(value: float) -> str:
    """A small quantity as a mixed fraction in eighths ("1/8", "1 1/2"), halves rounding up. Eighths only:
    a small amount snapped to fifths or sevenths ("1/5 tsp") is not a measure anyone has a spoon for."""
    eighths = max(1, int(value * 8 + 0.5))
    whole, remainder = divmod(eighths, 8)
    fraction = Fraction(remainder, 8)
    if remainder == 0:
        return str(whole)
    text = f"{fraction.numerator}/{fraction.denominator}"
    return text if whole == 0 else f"{whole} {text}"


def _format_metric(value: float) -> str:
    """Grams or millilitres after stepping down: whole numbers from 10 up, halves below ("2", "1.5")."""
    if value >= 10:
        return str(int(value + 0.5))
    halves = max(1, int(value * 2 + 0.5))
    whole, half = divmod(halves, 2)
    return f"{whole}.5" if half else str(whole)


def _scale_measure(value: float, unit: str) -> tuple[str, str]:
    """(quantity_display, unit) for a continuous measure after scaling: the unit steps down while the amount
    is too small for it, and an amount negligible even in the smallest unit becomes "1 pinch" or "1 dash".
    Never "0"."""
    stepped = False
    while unit in _STEP_DOWN and value < _STEP_DOWN[unit][2]:
        unit, per, _ = _STEP_DOWN[unit]
        value *= per
        stepped = True
    negligible = _NEGLIGIBLE.get(unit)
    if negligible is not None and value < negligible[0]:
        return "1", negligible[1]
    if stepped and unit in ("g", "ml"):
        return _format_metric(value), unit
    if stepped or (unit in _NEGLIGIBLE and value < 1):
        return _format_eighths(value), unit
    display = _format_quantity(value)
    # A quantity that still rounds to nothing (a unit this module has no ladder for) is at least one.
    return ("1" if display == "0" else display), unit


def _scale_quantity(quantity: float, unit: str | None, scale_factor: float) -> tuple[str, str | None]:
    scaled = quantity * scale_factor
    if unit in COUNTABLE_UNITS or unit is None:
        return str(max(1, round(scaled))), unit
    return _scale_measure(scaled, unit)


def scaled_cook_time(
    cook_time_minutes: int | None, servings_base: int | None, target_servings: int | None
) -> tuple[int | None, str | None]:
    """The cook time for target_servings, and the note explaining an adjustment (None when the time is
    unchanged). The ONE place this is decided: scale_recipe (the header's time) and the reasoning layer's
    context line both call it, so the two can never show different numbers for the same scaled recipe."""
    if cook_time_minutes is None or not servings_base or not target_servings:
        return cook_time_minutes, None
    scale_factor = target_servings / servings_base
    if _COOK_TIME_ADJUSTMENT_LOW <= scale_factor <= _COOK_TIME_ADJUSTMENT_HIGH:
        return cook_time_minutes, None
    return _adjust_cook_time(cook_time_minutes, scale_factor)


def _adjust_cook_time(cook_time_minutes: int, scale_factor: float) -> tuple[int, str]:
    """Cook time doesn't scale linearly with servings — doubling a recipe
    doesn't double how long it takes to cook, but a much larger or
    smaller batch does genuinely take somewhat more or less time (more
    mass to heat through, more surface area to brown, and so on). This
    applies a deliberately mild, sublinear adjustment (scale_factor to
    the power of 0.3) rather than pretending to compute a precise new
    time — it's a heuristic, not a physical simulation, and is only
    applied at all when the scale factor is large enough to matter."""
    adjusted = round(cook_time_minutes * (scale_factor**0.3))
    note = (
        f"Recipe scaled {scale_factor:.2g}x — cook time adjusted from "
        f"{cook_time_minutes} to approximately {adjusted} minutes; treat this as a "
        f"rough estimate, not a precise figure."
    )
    return adjusted, note


async def scale_recipe(db: Database, recipe_id: str, target_servings: int) -> ScaledRecipe:
    """Scales a recipe's ingredient quantities from its base servings to
    target_servings. Raises ValueError if no recipe with that id exists,
    or if target_servings isn't a positive integer."""
    if target_servings <= 0:
        raise ValueError("target_servings must be a positive integer")

    recipe = await get_recipe(db, recipe_id)
    scale_factor = target_servings / recipe.servings_base

    scaled_ingredients: list[ScaledIngredient] = []
    for ingredient in recipe.ingredients:
        if ingredient.unit in NON_SCALING_UNITS or ingredient.quantity is None:
            shown = _format_quantity(ingredient.quantity) if ingredient.quantity is not None else None
            unit_text, name_text = _agree(ingredient.name, ingredient.unit, shown)
            scaled_ingredients.append(
                ScaledIngredient(
                    name=ingredient.name,
                    quantity_display=(
                        _format_quantity(ingredient.quantity) if ingredient.quantity is not None else None
                    ),
                    unit=ingredient.unit,
                    importance=ingredient.importance,
                    notes=ingredient.notes,
                    unit_text=unit_text,
                    name_text=name_text,
                )
            )
            continue

        display, unit = _scale_quantity(ingredient.quantity, ingredient.unit, scale_factor)
        unit_text, name_text = _agree(ingredient.name, unit, display)
        scaled_ingredients.append(
            ScaledIngredient(
                name=ingredient.name,
                quantity_display=display,
                unit=unit,
                importance=ingredient.importance,
                notes=ingredient.notes,
                unit_text=unit_text,
                name_text=name_text,
            )
        )

    cook_time_minutes, cook_time_note = scaled_cook_time(
        recipe.cook_time_minutes, recipe.servings_base, target_servings
    )
    cook_time_adjusted = cook_time_note is not None

    return ScaledRecipe(
        id=recipe.id,
        name=recipe.name,
        original_servings=recipe.servings_base,
        target_servings=target_servings,
        scale_factor=round(scale_factor, 4),
        ingredients=scaled_ingredients,
        cook_time_minutes=cook_time_minutes,
        cook_time_adjusted=cook_time_adjusted,
        cook_time_note=cook_time_note,
    )
