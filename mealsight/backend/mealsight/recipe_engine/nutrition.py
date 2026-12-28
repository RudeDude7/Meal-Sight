"""calculate_nutrition — sums per-ingredient nutrition for one recipe.

Deterministic, no LLM calls. Every ingredient is resolved to its
canonical name using the exact same normalizer and synonym resolution
the ingredient matcher uses (mealsight.matching), so "Chopped onion" and
a nutrition_reference row filed under "onion" connect the same way they
would during real pantry matching.

CRITICAL: coverage is reported on every result. If nutrition data only
exists for 6 of a recipe's 10 ingredients, the total is computed from
those 6 and labeled as partial — never presented as if it covered the
whole recipe. high_protein is only applied when coverage exceeds 80%,
and low_carb and low_calorie only when EVERY ingredient is counted (a
total with something left out is a floor, which cannot show that a
recipe is low in anything): a tag derived from incomplete data is
actively misleading, worse than no tag at all.
"""

from __future__ import annotations

from mealsight.config.settings import settings
from mealsight.db.connection import Database
from mealsight.matching.normalize import normalize_ingredient
from mealsight.matching.synonyms import load_synonym_map, resolve_canonical
from mealsight.pantry.amounts import to_package_amount
from mealsight.pantry.density import DENSITY_G_PER_ML
from mealsight.recipe_engine.models import NutritionResult
from mealsight.recipe_engine.search import get_recipe

# WHAT HAS A WEIGHT. A line is weighed only when its unit says how much it is: a mass, a volume, or one of
# the countable units in the table below. A bare count ("4 Eggs", "12 Cashew nuts", "2 large Carrots") says
# how many but not how heavy, and nothing in the recipe or this project knows what one of that ingredient
# weighs, so such a line is LEFT OUT of the sum and out of the coverage count, and the coverage note says so.
# The one exception is a measure that states its own weight ("2 (460g) Chicken Legs": stated_amount).
# It used to be given 100 g each (so 12 cashew nuts were 1.2 kg), a made-up weight that made 133 recipes'
# figures look complete while being wrong by hundreds of calories. There is deliberately no per-ingredient
# weight table: a figure built from guessed weights is worse than a figure that says what it left out.
#
# Grams per unit, for units that are a measure or a convention and not a guess at an ingredient's size.
# Mass units convert exactly. A volume converts through the ingredient's own density when
# mealsight.pantry.density holds one (USDA household measures, King Arthur chart): a cup of flour is 120 g,
# of cumin 2.1 g a teaspoon. Only an ingredient WITHOUT a density falls back to the flat water-like figures in
# the table below, which are wrong for anything that is not water (flour is lighter, honey heavier, ground
# spices about half as heavy again): those lines are counted at a guess, and are the open question. Of the
# countable units only four are kept, each because it has one accepted size: a clove of garlic (5 g), a 400 g
# can, a pinch and a dash (negligible by definition). The others were removed on 2026-12-27 because their
# weight depends on what is being counted, not on the unit: "stick" was 113 g, a US butter stick, and in this
# corpus it is only ever celery or rosemary; "piece", "bunch", "packet", "slice" and "handful" are the same
# kind of guess. A line in one of them is left out of the sum like any other unweighable line.
UNIT_TO_GRAMS: dict[str, float] = {
    "g": 1.0,
    "kg": 1000.0,
    "oz": 28.35,
    "lb": 453.6,
    "ml": 1.0,
    "l": 1000.0,
    "cup": 240.0,
    "tbsp": 15.0,
    "tsp": 5.0,
    "clove": 5.0,
    "can": 400.0,
    "dash": 0.5,
    "pinch": 0.3,
}

MIN_COVERAGE_PCT_FOR_TAGS = 80.0
# THE FLOOR. Below this share of ingredients counted, or with ANY critical ingredient left out (for any
# reason: no weight, or no nutrition data), no figure is given at all. A total missing the main ingredient is
# not a smaller version of the dish's nutrition, it is a different number (Rosol, a chicken soup, came out at
# 6 kcal with its chicken left out), and a caveat under it does not stop anyone reading it.
MIN_COVERAGE_PCT_TO_REPORT = 50.0
_NAMES_SHOWN = 4
_IMPORTANCE_ORDER = {"critical": 0, "important": 1, "optional": 2}

_NUTRITION_FIELDS = ("calories", "protein", "carbs", "fat", "fiber", "sodium")


def _quantity_to_grams(quantity: float | None, unit: str | None) -> float | None:
    """Grams for a quantity in a unit that says how much it is; None for no quantity, no unit (a bare count)
    or a unit this table does not know. None means the line is not counted, not that it weighs nothing."""
    if quantity is None or unit is None:
        return None
    grams_per_unit = UNIT_TO_GRAMS.get(unit)
    if grams_per_unit is None:
        return None
    return quantity * grams_per_unit


# The volume units the flat table below weighs. A density is applied to these and to no others, so which lines
# are counted does not change (only how much they weigh).
_VOLUME_UNITS = frozenset({"ml", "l", "cup", "tbsp", "tsp"})


def _line_grams(quantity: float | None, unit: str | None, canonical: str) -> float | None:
    """Grams for one line. A volume goes through the ingredient's density when one is held, else through the
    flat figure (see UNIT_TO_GRAMS); everything else is as it was."""
    if quantity is not None and unit in _VOLUME_UNITS:
        density = DENSITY_G_PER_ML.get(canonical)
        in_ml = to_package_amount(quantity, unit)
        if density is not None and in_ml is not None and in_ml[1] == "ml":
            return in_ml[0] * density
    return _quantity_to_grams(quantity, unit)


def _names_phrase(names: list[str]) -> str:
    shown = [name.lower() for name in names[:_NAMES_SHOWN]]
    more = len(names) - len(shown)
    if more > 0:
        return f"{', '.join(shown)} and {more} more"
    return shown[0] if len(shown) == 1 else f"{', '.join(shown[:-1])} and {shown[-1]}"


def unmeasured_clause(no_weight: list[str], no_data: list[str]) -> str:
    """Why ingredients could not be added up, said as a fact about the RECIPE's own data. It must never read
    as the app failing to see the user's pantry: a count of eggs is a perfectly good egg in the fridge and
    a quantity nobody can turn into grams."""
    parts = []
    if no_weight:
        parts.append(f"the recipe gives {_names_phrase(no_weight)} as counts or measures rather than weights")
    if no_data:
        parts.append(f"there is no nutrition data on file for {_names_phrase(no_data)}")
    return " and ".join(parts)


def _withheld_note(no_weight: list[str], no_data: list[str], critical_left_out: bool) -> str:
    """Why there is no figure, in the user's words, about the recipe's data and not the pantry."""
    clause = unmeasured_clause(no_weight, no_data)
    if not clause:
        return "No nutrition figure: this recipe has no ingredients to measure."
    if critical_left_out:
        return (
            f"No nutrition figure for this recipe: {clause}, and a total without its main ingredients "
            "would not describe the dish. This is about the recipe's data, not your pantry."
        )
    return (
        f"No nutrition figure for this recipe: {clause}, which is too much of it for a total to mean "
        "anything. This is about the recipe's data, not your pantry."
    )


async def calculate_nutrition(db: Database, recipe_id: str, servings: int) -> NutritionResult:
    """Per-serving nutrition for one recipe at the requested servings.

    A recipe's stored ingredient quantities are for its own servings_base.
    This scales them to the requested servings first (the same scaling
    scale_recipe applies), sums the nutrition of the scaled quantities,
    then divides by the requested servings. The result is that per-serving
    values do NOT depend on how many servings were requested: Pierogi
    (servings_base 4) is the same ~1,860 kcal per serving at 1, 2 or 4.
    The requested servings is what the result reports (NutritionResult.
    servings) and what the whole-dish totals are scaled to.

    Raises ValueError if no recipe with that id exists, or servings isn't
    a positive integer."""
    if servings <= 0:
        raise ValueError("servings must be a positive integer")

    recipe = await get_recipe(db, recipe_id)
    synonym_map = await load_synonym_map(db)

    totals = dict.fromkeys(_NUTRITION_FIELDS, 0.0)
    covered = 0
    total_ingredients = len(recipe.ingredients)
    unmeasured: list[tuple[int, str]] = []  # (importance rank, name) of every line left out
    no_weight: list[tuple[int, str]] = []
    no_data: list[tuple[int, str]] = []
    critical_left_out = False

    for ingredient in recipe.ingredients:
        canonical = resolve_canonical(normalize_ingredient(ingredient.name), synonym_map)
        row = await db.fetch_one(
            "SELECT calories_per_100g, protein_per_100g, carbs_per_100g, fat_per_100g, "
            "fiber_per_100g, sodium_per_100g FROM nutrition_reference WHERE ingredient = ?",
            (canonical,),
        )
        grams: float | None = None
        if row is not None:
            grams = _line_grams(ingredient.quantity, ingredient.unit, canonical)
        if (
            grams is None
            and row is not None
            and ingredient.unit is None
            and ingredient.stated_amount is not None
        ):
            # A bare count whose measure states its own weight ("2 (460g)"): the whole line, as written.
            grams = _quantity_to_grams(ingredient.stated_amount, ingredient.stated_unit)
        if row is None or grams is None:
            entry = (_IMPORTANCE_ORDER.get(ingredient.importance, 1), ingredient.name.strip())
            unmeasured.append(entry)
            (no_data if row is None else no_weight).append(entry)
            critical_left_out = critical_left_out or ingredient.importance == "critical"
            continue

        covered += 1
        factor = grams / 100.0
        totals["calories"] += (row["calories_per_100g"] or 0.0) * factor
        totals["protein"] += (row["protein_per_100g"] or 0.0) * factor
        totals["carbs"] += (row["carbs_per_100g"] or 0.0) * factor
        totals["fat"] += (row["fat_per_100g"] or 0.0) * factor
        totals["fiber"] += (row["fiber_per_100g"] or 0.0) * factor
        totals["sodium"] += (row["sodium_per_100g"] or 0.0) * factor

    # Scale the base-quantity totals to the requested servings, then divide
    # by the requested servings (algebraically totals / servings_base).
    scale_factor = servings / recipe.servings_base if recipe.servings_base > 0 else 1.0
    per_serving = {field: value * scale_factor / servings for field, value in totals.items()}
    coverage_pct = (covered / total_ingredients * 100) if total_ingredients else 0.0

    # Left-out lines make every total a lower bound. A lower bound can prove "at least" (high protein) but
    # never "at most", so the two LOW tags need every ingredient counted; high_protein keeps the 80% rule.
    tags: list[str] = []
    if coverage_pct > MIN_COVERAGE_PCT_FOR_TAGS:
        if per_serving["protein"] > settings.high_protein_threshold_g:
            tags.append("high_protein")
        if covered == total_ingredients:
            if per_serving["carbs"] < settings.low_carb_threshold_g:
                tags.append("low_carb")
            if per_serving["calories"] < settings.low_calorie_threshold:
                tags.append("low_calorie")

    unmeasured_names = [name for _rank, name in sorted(unmeasured, key=lambda pair: pair[0])]
    no_weight_names = [name for _rank, name in sorted(no_weight, key=lambda pair: pair[0])]
    no_data_names = [name for _rank, name in sorted(no_data, key=lambda pair: pair[0])]
    withheld = total_ingredients == 0 or coverage_pct < MIN_COVERAGE_PCT_TO_REPORT or critical_left_out
    if withheld:
        tags = []
        coverage_note = _withheld_note(no_weight_names, no_data_names, critical_left_out)
    elif covered == total_ingredients and total_ingredients > 0:
        coverage_note = f"Nutrition calculated from all {total_ingredients} ingredients."
    else:
        coverage_note = (
            f"Nutrition calculated from {covered} of {total_ingredients} ingredients "
            f"({coverage_pct:.0f}% coverage); {unmeasured_clause(no_weight_names, no_data_names)}, so "
            "these figures are lower bounds and the real values are higher."
        )

    return NutritionResult(
        recipe_id=recipe.id,
        servings=servings,
        calories=None if withheld else round(per_serving["calories"], 1),
        protein_g=None if withheld else round(per_serving["protein"], 1),
        carbs_g=None if withheld else round(per_serving["carbs"], 1),
        fat_g=None if withheld else round(per_serving["fat"], 1),
        fiber_g=None if withheld else round(per_serving["fiber"], 1),
        sodium_mg=None if withheld else round(per_serving["sodium"], 1),
        withheld=withheld,
        lower_bound=not withheld and covered < total_ingredients,
        unmeasured_ingredients=unmeasured_names,
        unmeasured_no_weight=no_weight_names,
        unmeasured_no_data=no_data_names,
        ingredients_covered=covered,
        ingredients_total=total_ingredients,
        coverage_pct=round(coverage_pct, 1),
        tags=tags,
        coverage_note=coverage_note,
    )
