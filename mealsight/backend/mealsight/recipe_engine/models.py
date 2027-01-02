"""Typed result shapes for the Recipe Engine tools."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, computed_field

from mealsight.matching.assumed_available import is_assumed_available
from mealsight.matching.models import Importance

SubstitutionReason = Literal["unavailable", "allergic", "dietary", "dislike"]


class RecipeSummary(BaseModel):
    """A compact recipe listing — what search_recipes returns. No
    ingredient matching here; that's a separate call (mealsight.matching)."""

    model_config = ConfigDict(frozen=True)

    id: str
    name: str
    cuisine: str | None
    meal_type: str | None
    cook_time_minutes: int | None
    dietary_tags: list[str]
    # The servings the listed cook time is for. Lets a later step scale the time exactly as scale_recipe does.
    servings_base: int | None = None


class SearchResults(BaseModel):
    """What search_recipes returns: the (possibly capped) list of
    summaries, plus total_matched — how many recipes satisfied every
    filter before the max_results cap was applied. A caller needs both:
    len(results) alone can't distinguish "there were only 3 matches" from
    "there were 200 matches and this is the first 3"."""

    model_config = ConfigDict(frozen=True)

    results: list[RecipeSummary]
    total_matched: int
    # Requested restrictions the engine could NOT check (mealsight.matching.diet.UNENFORCED, or any
    # name it does not recognise). The results are NOT filtered by them; a caller must not mistake
    # them for filtered results.
    unenforced_restrictions: list[str] = []
    # Recipes removed because their ingredient list broke an ingredient-enforced restriction.
    excluded_by_ingredient_restrictions: int = 0


class ReverseMatchedRecipe(BaseModel):
    """One get_recipe_by_ingredients result. match_percentage is what
    FRACTION OF THE SUPPLIED ingredient list this recipe actually uses
    (mode "uses_list"; in mode "cookable" it is the fraction of the
    RECIPE the supplied items cover, the matcher's own score)
    — the opposite denominator from search_recipes' own pantry-overlap
    pre-ranking (_pantry_overlap_score, matched / the RECIPE's own
    ingredient count) — see get_recipe_by_ingredients' own module
    docstring for why that distinction is the entire point of this
    tool. recipe_ingredient_count is included for context only (how
    big the recipe's own full ingredient list is), never part of the
    ranking itself."""

    model_config = ConfigDict(frozen=True)

    id: str
    name: str
    cuisine: str | None
    meal_type: str | None
    cook_time_minutes: int | None
    match_percentage: float
    matched_ingredient_names: list[str]
    recipe_ingredient_count: int
    # Mode "cookable" only: the recipe's lines the supplied items do not cover (empty otherwise).
    missing_ingredient_names: list[str] = []


class ReverseSearchResults(BaseModel):
    """What get_recipe_by_ingredients returns. total_matched is how
    many recipes cleared minimum_match_percentage before max_results
    capped the list — the same "both the capped list and the real
    total" shape SearchResults already established."""

    model_config = ConfigDict(frozen=True)

    results: list[ReverseMatchedRecipe]
    total_matched: int


class RecipeIngredient(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    quantity: float | None
    unit: str | None
    importance: Importance
    raw_measure: str | None
    # Extra uses of the same ingredient that could not be added into one quantity ("plus drizzle").
    notes: list[str] = []
    # The weight or volume of the WHOLE line when the recipe states one for a bare count ("2 (460g)"), as
    # written (amount and unit, no conversion). Nutrition weighs the line from it instead of leaving it out.
    stated_amount: float | None = None
    stated_unit: str | None = None


class RecipeDetail(BaseModel):
    """The full recipe, as returned by get_recipe."""

    model_config = ConfigDict(frozen=True)

    id: str
    name: str
    cuisine: str | None
    meal_type: str | None
    cook_time_minutes: int | None
    difficulty: str | None
    servings_base: int
    dietary_tags: list[str]
    ingredients: list[RecipeIngredient]
    steps: list[str]
    image_url: str | None


class ScaledIngredient(BaseModel):
    """One ingredient after scale_recipe has adjusted it — quantity_display
    is the human-readable, already-fraction-formatted string ("1/4", "1
    1/2", "2"), never a raw float."""

    model_config = ConfigDict(frozen=True)

    name: str
    quantity_display: str | None
    unit: str | None
    importance: Importance
    notes: list[str] = []
    # The unit and the name as they read beside THIS quantity ("1 bunch", "2 bunches"; "1 Tomato"),
    # from the one rule in mealsight.utils.plurals. `unit` and `name` stay as the recipe wrote them.
    unit_text: str | None = None
    name_text: str | None = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def assumed_available(self) -> bool:
        """Water and ice: not something to buy (mealsight.matching.assumed_available). Presentation only."""
        return is_assumed_available(self.name)


class ScaledRecipe(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    name: str
    original_servings: int
    target_servings: int
    scale_factor: float
    ingredients: list[ScaledIngredient]
    cook_time_minutes: int | None
    cook_time_adjusted: bool
    cook_time_note: str | None


class NutritionResult(BaseModel):
    """Per-serving nutrition totals for one recipe. Coverage is reported
    on every result — a total computed from partial data is always
    labeled as such, never presented as if it were complete."""

    model_config = ConfigDict(frozen=True)

    recipe_id: str
    servings: int
    # None, all six together, when `withheld`: too little of the recipe could be measured for a total to
    # mean anything (under half the ingredients, or a critical one left out). coverage_note says why.
    calories: float | None
    protein_g: float | None
    carbs_g: float | None
    fat_g: float | None
    fiber_g: float | None
    sodium_mg: float | None
    withheld: bool = False
    # True for a figure computed from only some of the ingredients: a floor, shown as "at least".
    lower_bound: bool = False
    # Every ingredient left out of the sum, the most important first (all of them, not just the shown few).
    unmeasured_ingredients: list[str] = []
    # Why each was left out. Both are facts about the RECIPE's data, never about the pantry: the recipe gives
    # a count or measure with no weight (no_weight), or the reference table holds no nutrition data (no_data).
    unmeasured_no_weight: list[str] = []
    unmeasured_no_data: list[str] = []
    # Lines counted at a typical size (one onion, a cup of chopped carrot), not a weight the recipe gave.
    # Any such line makes the figure an estimate ("about"), whether or not it is also a floor.
    typical_weights: list[str] = []
    estimated: bool = False
    ingredients_covered: int
    ingredients_total: int
    coverage_pct: float
    tags: list[str]
    coverage_note: str


class SubstitutionSuggestion(BaseModel):
    model_config = ConfigDict(frozen=True)

    substitute: str
    ratio: str
    flavor_impact: Literal["minimal", "noticeable", "significant"]
    notes: str | None


class SubstitutionResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    ingredient: str
    reason: SubstitutionReason
    suggestions: list[SubstitutionSuggestion]
    excluded_count: int
