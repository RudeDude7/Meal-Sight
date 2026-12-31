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

from typing import Any

from mealsight.config.settings import settings
from mealsight.db.connection import Database
from mealsight.matching.normalize import normalize_ingredient, nutrition_key
from mealsight.matching.synonyms import load_synonym_map, resolve_canonical
from mealsight.pantry.deduction import INDIVISIBLE_UNITS
from mealsight.pantry.line_weight import LineWeight, line_weight
from mealsight.recipe_engine.models import NutritionResult
from mealsight.recipe_engine.search import get_recipe

# WHAT HAS A WEIGHT: mealsight.pantry.line_weight, the same definition the cook and the sufficiency check use.
# A line is weighed when the recipe gives a mass, when it gives a volume of something with a held density, or
# when USDA's food portions give a TYPICAL weight for it (one onion, a cup of chopped carrot): that last kind
# is an estimate and the figure says so ("about N, from typical sizes"). A bare count with no portion, or a
# volume with no density, is LEFT OUT of the sum and out of the coverage count, and the coverage note says so.
# The one other exception is a measure that states its own weight ("2 (460g) Chicken Legs": stated_amount).
# There is no flat 240 g a cup for an ingredient without a density: that was water, and it was off by more
# than 10% on 60% of the lines it covered. A bare count used to be given 100 g each (12 cashew nuts were
# 1.2 kg), which made 133 recipes' figures look complete while being wrong by hundreds of calories.
#
# Conventions kept (a unit that is a convention, not a size): a pinch and a dash are negligible by definition;
# a 400 g can and a 5 g clove are the accepted sizes and are labelled typical. The others were removed on
# 2026-12-27 because their weight depends on what is being counted ("stick", "piece", "bunch", "packet",
# "slice", "handful").
UNIT_TO_GRAMS: dict[str, float] = {
    "clove": 5.0,
    "can": 400.0,
    "dash": 0.5,
    "pinch": 0.3,
}
_TYPICAL_UNITS = frozenset({"clove", "can"})

MIN_COVERAGE_PCT_FOR_TAGS = 80.0
# THE FLOOR. Below this share of ingredients counted, or with ANY critical ingredient left out (for any
# reason: no weight, or no nutrition data), no figure is given at all. A total missing the main ingredient is
# not a smaller version of the dish's nutrition, it is a different number (Rosol, a chicken soup, came out at
# 6 kcal with its chicken left out), and a caveat under it does not stop anyone reading it.
MIN_COVERAGE_PCT_TO_REPORT = 50.0
_NAMES_SHOWN = 4
_IMPORTANCE_ORDER = {"critical": 0, "important": 1, "optional": 2}

_NUTRITION_FIELDS = ("calories", "protein", "carbs", "fat", "fiber", "sodium")


def _line_grams(ingredient: Any, canonical: str) -> LineWeight | None:
    """What one recipe line weighs (mealsight.pantry.line_weight), else the one unit convention it has."""
    weight = line_weight(
        ingredient.quantity,
        ingredient.unit,
        canonical,
        text=f"{ingredient.name} {ingredient.raw_measure or ''}",
    )
    if weight is not None:
        return weight
    unit = ingredient.unit
    if ingredient.quantity is not None and unit in UNIT_TO_GRAMS:
        return LineWeight(ingredient.quantity * UNIT_TO_GRAMS[unit], unit in _TYPICAL_UNITS, f"a {unit}")
    return None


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
    typical: list[str] = []  # lines weighed at a typical size: they make the figure an estimate

    for ingredient in recipe.ingredients:
        canonical = resolve_canonical(normalize_ingredient(ingredient.name), synonym_map)
        # "unsalted butter" has its own figures (11 mg sodium, not 643): look under the name that keeps what
        # changes nutrition first, then under the matching key.
        sql = (
            "SELECT calories_per_100g, protein_per_100g, carbs_per_100g, fat_per_100g, "
            "fiber_per_100g, sodium_per_100g FROM nutrition_reference WHERE ingredient = ?"
        )
        row = await db.fetch_one(sql, (resolve_canonical(nutrition_key(ingredient.name), synonym_map),))
        if row is None:
            row = await db.fetch_one(sql, (canonical,))
        weight: LineWeight | None = None
        if (
            row is not None
            and ingredient.stated_amount is not None
            and (ingredient.unit is None or ingredient.unit in INDIVISIBLE_UNITS)
        ):
            # A count or a can/tin/packet whose measure states its own weight ("2 (460g)", "1 - 14-ounce
            # can"): the whole line, as written. Measured beats assumed: this comes before any typical size
            # or the 400 g default for a can.
            weight = line_weight(ingredient.stated_amount, ingredient.stated_unit, canonical)
        if weight is None and row is not None:
            weight = _line_grams(ingredient, canonical)
        if row is None or weight is None:
            entry = (_IMPORTANCE_ORDER.get(ingredient.importance, 1), ingredient.name.strip())
            unmeasured.append(entry)
            (no_data if row is None else no_weight).append(entry)
            critical_left_out = critical_left_out or ingredient.importance == "critical"
            continue

        covered += 1
        if weight.typical:
            typical.append(ingredient.name.strip())
        factor = weight.grams / 100.0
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
    # A tag is a claim ("high protein"); one resting on a typical size is not made.
    tags: list[str] = []
    if coverage_pct > MIN_COVERAGE_PCT_FOR_TAGS and not typical:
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

    typical_names = list(dict.fromkeys(name.lower() for name in typical))
    if typical_names and not withheld:
        coverage_note += (
            f" About: {_names_phrase(typical_names)} {'is' if len(typical_names) == 1 else 'are'} counted "
            "at a typical size, so the figures are estimates, not measurements."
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
        typical_weights=[] if withheld else typical_names,
        estimated=bool(typical_names) and not withheld,
    )
