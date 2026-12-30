"""Typed shapes for multi-day meal planning."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class CoveredIngredient(BaseModel):
    """A recipe line the pantry covers only by a substitute or a less specific form: still something to see on
    the shopping list (with the note), but not missing outright."""

    model_config = ConfigDict(frozen=True)

    name: str
    importance: str
    note: str


class PlanDaySpec(BaseModel):
    """What the user has said about one calendar day of a plan.

    open: the scheduler chooses (or re-chooses) it. locked: keep exactly this recipe. off: nothing is
        cooked that day (eating out, away). done: already cooked: the recipe still counts as used (no repeat,
        protein cap, cuisine adjacency) but asks nothing more of the pantry or the shopping list, EXCEPT
        `still_needed`: what it was missing when it was cooked is still something to buy.
        recipe_name only rides along so a locked recipe that no
        longer exists can still be named to the user. leftover: nothing is cooked; the day named by
        source_index cooks enough for this day too.

    servings is what THIS day was planned for, so a day the user fixed keeps its own figure when the plan's
        default changes: for a locked or open day, the portions eaten per eating day (leftover days eating
        from it come on top of that); for a done day, the servings that were actually made, as the meal
        history recorded them. Absent (an older plan, or a day the user has said nothing about), the day
        takes the plan's servings.
    """

    model_config = ConfigDict(frozen=True)

    state: Literal["open", "locked", "off", "done", "leftover"] = "open"
    recipe_id: str | None = None
    recipe_name: str | None = None
    # leftover only: the earlier day whose cook this day eats (mealsight.planning.leftovers).
    source_index: int | None = None
    servings: int | None = Field(default=None, ge=1, le=24)
    # done only: the ingredients this day was MISSING when it was cooked. A cook can only take off what the
    # pantry holds, so these were not used from stock and were not bought: they stay on the shopping list
    # (the ones the pantry still lacks) instead of disappearing with the day.
    still_needed: list[str] = Field(default_factory=list, max_length=100)


class PlanCandidate(BaseModel):
    """One recipe candidate the scheduler can assign to a day —
    fully assembled by the orchestration layer (mealsight.agent.
    meal_planner) via existing recipe_engine/pantry_manager/
    user_intelligence tools before build_schedule ever sees it. The
    scheduler itself never fetches anything; this is its entire input
    shape, one entry per candidate."""

    model_config = ConfigDict(frozen=True)

    recipe_id: str
    name: str
    cuisine: str | None
    meal_type: str | None
    cook_time_minutes: int | None
    match_score: float
    can_cook: bool
    critical_missing: list[str]
    # What would actually need to be BOUGHT — recipe_engine's own
    # missing_items (post-substitution). This is the set overlap
    # scoring optimizes over, since overlap on something already in the
    # pantry saves nothing at the register.
    missing_ingredient_names: list[str]
    # matched + missing + partial — the recipe's full ingredient set,
    # used only to derive protein_type (see meal_planner.py).
    all_ingredient_names: list[str]
    protein_type: str | None
    # Which currently-expiring pantry items this recipe would use up.
    uses_expiring_ingredient_names: list[str]
    cuisine_score: float
    repetition_score: float
    repetition_recommendation: str | None
    # Calendar days from TODAY until each expiring ingredient above runs out (0 = today). With it the
    # scheduler counts an ingredient as a use only on days it is still good, so "spinach expires
    # Tuesday" means a plan day after Tuesday does not get credit for it. Empty (the default) means
    # "no dates known": always usable.
    expiring_days_remaining: dict[str, int] = Field(default_factory=dict)
    # Recipe lines the pantry already has (matched), and ones it only covers by a substitute.
    matched_ingredient_names: list[str] = Field(default_factory=list)
    # canonical matched name -> the recipe's own spelling of that line (to find its quantity)
    matched_recipe_names: dict[str, str] = Field(default_factory=dict)
    covered_ingredients: list[CoveredIngredient] = Field(default_factory=list)
    # The user's own rating of this recipe as a ranking adjustment
    # (match_rank.recipe_rating_adjustment): positive for a liked dish, negative for a disliked one,
    # 0 when unrated. The same lift a recommendation gives.
    rating_adjustment: float = 0.0
    # How recently this recipe was seen, 0 to 1 (see planning/variety.py), and a sentence saying why. A SOFT
    # penalty in scoring, waived for a liked dish; never a filter.
    variety_score: float = 0.0
    seen_note: str | None = None


class DayAssignment(BaseModel):
    """One day of a built schedule — build_schedule's own output shape,
    before the orchestration layer enriches it with scaled servings,
    grocery detail, and nutrition (see meal_planner.py's own
    MealPlanDay, the public, API-facing shape)."""

    model_config = ConfigDict(frozen=True)

    day_index: int
    recipe_id: str
    name: str
    cuisine: str | None
    protein_type: str | None
    match_score: float
    can_cook: bool
    uses_expiring_ingredient_names: list[str]
    missing_ingredient_names: list[str]
    # missing_ingredient_names this day shares with at least one EARLIER
    # day in the same plan — the direct, reportable evidence the
    # cross-day overlap optimization actually did something.
    shared_missing_ingredient_names: list[str]
    cuisine_repeat_forced: bool
    # True when the user fixed this day (a lock): the scheduler planned around it and did not choose it.
    locked: bool = False
    # The expiring ingredients this day uses, mapped to days from today until each expires, so a caller can
    # turn them into dates ("spinach, expires Tue Dec 16").
    expiring_days_remaining: dict[str, int] = Field(default_factory=dict)
    matched_ingredient_names: list[str] = Field(default_factory=list)
    # canonical matched name -> the recipe's own spelling of that line (to find its quantity)
    matched_recipe_names: dict[str, str] = Field(default_factory=dict)
    covered_ingredients: list[CoveredIngredient] = Field(default_factory=list)
    # Set when a recipe the user saw or cooked recently was chosen anyway (nothing better fit).
    seen_note: str | None = None


class ScheduleResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    days: list[DayAssignment]
    # Open days no eligible recipe could fill (only when the caller allowed a partial plan), and why.
    unfilled: list[int] = Field(default_factory=list)
    unfilled_reason: str | None = None


class PlanConstraintsUnsatisfiable(Exception):
    """Raised by build_schedule when there is no honest way to fill
    every requested day from the candidates it was given — never
    silently returned as a partial plan. Names which day (0-based)
    first ran out of eligible candidates and why."""

    def __init__(self, day_index: int, reason: str, suggestions: list[dict[str, Any]] | None = None) -> None:
        super().__init__(f"Day {day_index + 1}: {reason}")
        self.day_index = day_index
        self.reason = reason
        # What WOULD give a plan, when anything would: relaxations the caller worked out. Empty for a request
        # that nothing short of a different request can satisfy.
        self.suggestions = suggestions or []
