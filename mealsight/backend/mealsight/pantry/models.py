"""Typed input/result shapes for the Pantry Manager."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator

from mealsight.matching.assumed_available import is_assumed_available
from mealsight.matching.models import Importance
from mealsight.utils.names import clean_name

FreshnessFilter = Literal["expiring_soon", "fresh", "all"]

GrocerySection = Literal["produce", "protein", "dairy", "bakery", "pantry", "frozen", "spices", "other"]


class PantryItemInput(BaseModel):
    """One item as reported by a caller (typically vision analysis) —
    the input shape for update_pantry."""

    model_config = ConfigDict(frozen=True)

    name: str
    quantity: float | None
    unit: str | None
    category: str

    @field_validator("unit", mode="before")
    @classmethod
    def _clean_unit(cls, value: object) -> object:
        # A unit read from a photo or typed is text like any name: no control or steering characters.
        return (clean_name(value) or None) if isinstance(value, str) else value

    # The CONDITION a photo observed ("fresh", "wilted", ...), not how old the item is: it says nothing about
    # the expiry date and stays "fresh" for food that expired weeks ago. Expiry is days_remaining (from the
    # printed or estimated date). The column keeps its old name; vision_condition is what it would be called.
    freshness_status: str = "fresh"
    # True only when a photo actually reported a freshness observation.
    # freshness_status falls back to "fresh" to fill the column, and that
    # fallback is not evidence of anything, so update_pantry must not
    # treat it as such.
    freshness_observed: bool = False
    # What vision wrote for this item, kept on the row even when the displayed name was cleaned or corrected.
    vision_text: str | None = None
    vision_confidence: str | None = None
    vision_uncertain: bool = False


class PantryItem(BaseModel):
    """One row of the pantry table, as returned by get_pantry.

    expiry_date is the date the item is counted down to, and expiry_source says where it came from:
    "printed" (the user typed the date on the packaging), "derived" (computed from the manufactured_date
    and duration the user gave) or "estimated" (the day it was added plus estimated_shelf_days, a guess
    from a table). days_remaining is whole calendar days from today (in the zone the caller asked for)
    to expiry_date: None only when it is an
    estimate and estimated_shelf_days itself is unknown."""

    model_config = ConfigDict(frozen=True)

    id: int
    # The match key (normalised). Shown as typed via display_name when that is set.
    name: str
    display_name: str | None = None
    quantity: float | None
    unit: str | None
    category: str
    # The condition a photo last observed ("fresh", "wilted", ...): NOT date-based and NOT how long it has
    # been in the pantry. Use days_remaining for expiry. (Kept under its old name; see PantryItemInput.)
    freshness_status: str
    estimated_shelf_days: int | None
    days_remaining: int | None
    added_date: datetime
    last_seen_date: datetime
    source: str
    expiry_date: date | None = None
    expiry_source: Literal["estimated", "printed", "derived"] = "estimated"
    manufactured_date: date | None = None
    duration_value: int | None = None
    duration_unit: str | None = None
    vision_text: str | None = None
    vision_confidence: str | None = None
    vision_uncertain: bool = False
    # A real amount for a packaged item; all None for an item without one. See mealsight/pantry/amounts.py.
    package_amount: float | None = None
    package_unit: Literal["g", "ml"] | None = None
    remaining_amount: float | None = None
    # remaining as a fraction of the containers on hand (0 to 1); None when no amount is tracked.
    fullness: float | None = None
    # True when the containers were not all one size, so the size and the container count are averages, not
    # facts: show only what is left. See the sizes_differ column in db/schema/pantry.sql.
    sizes_differ: bool = False
    # How the quantity reads to a person ("1 bunch", "2 bunches", "4 3/4 tomatoes"), made by
    # pantry.quantity_display.quantity_label so no screen needs its own plural rule. None when unknown.
    quantity_text: str | None = None


class PantryChangeDetail(BaseModel):
    """What update_pantry did with one input item."""

    model_config = ConfigDict(frozen=True)

    name: str
    canonical_name: str
    action: Literal["added", "updated"]
    quantity_after: float | None
    # What the row held before an update (None for an added row or an unknown amount), and its unit.
    quantity_before: float | None = None
    unit: str | None = None
    # The amounts as a person says them ("2 bunches", "1 bunch"), from pantry.quantity_display.quantity_label.
    quantity_text: str | None = None
    quantity_before_text: str | None = None
    # Set when the sighting's count was a fraction of something used whole (1.5 packets) and was rounded to
    # the nearest whole one: the count as the photo gave it.
    rounded_from: float | None = None


class FlaggedPantryItem(BaseModel):
    """A pre-existing pantry item whose last_seen_date is older than
    settings.stale_pantry_item_days — not necessarily part of the batch
    that triggered this flag, since a stale item is by definition one
    that hasn't been reported in a while."""

    model_config = ConfigDict(frozen=True)

    id: int
    name: str
    last_seen_date: datetime
    days_since_seen: int


class PantryUpdateResult(BaseModel):
    """What update_pantry returns: counts plus per-item and per-flag
    detail, so a caller can both summarize ("added 3, updated 2") and
    inspect exactly what happened to any specific item."""

    model_config = ConfigDict(frozen=True)

    added_count: int
    updated_count: int
    flagged_count: int
    details: list[PantryChangeDetail]
    flagged_items: list[FlaggedPantryItem]


class RemovalItemInput(BaseModel):
    """One item to remove from the pantry — from cooking a recipe,
    throwing something out, or any other consumption."""

    model_config = ConfigDict(frozen=True)

    name: str
    quantity_used: float
    used_for_recipe: str | None = None
    # For a packaged item with a tracked amount: how much to draw from what is left, in g or ml. quantity_used
    # is ignored for such a row (a count of containers would mean something else).
    amount_used: float | None = None
    amount_unit: Literal["g", "ml"] | None = None


class RemovalDetail(BaseModel):
    """What remove_items did with one requested removal.
    quantity_removed is always <= what was actually present — over-
    removal is clamped, never driven negative — and discrepancy reports
    exactly how much of the request that clamp had to drop, so a caller
    can tell "assumed to be all gone" apart from "removed exactly what
    was asked."""

    model_config = ConfigDict(frozen=True)

    name: str
    canonical_name: str
    found: bool
    quantity_requested: float
    quantity_removed: float
    quantity_remaining: float
    discrepancy: float
    deleted: bool
    # Set only for a draw from a tracked amount. quantity_* then count containers (what is left in play),
    # and these say how much of the amount was asked for, taken and is left, in amount_unit.
    amount_unit: str | None = None
    amount_requested: float | None = None
    amount_removed: float | None = None
    amount_remaining: float | None = None
    containers_before: float | None = None


class RemovalResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    details: list[RemovalDetail]


class ExpiringItem(BaseModel):
    """One pantry item flagged by flag_expiring — already sorted by
    urgency (most negative days_remaining, i.e. most overdue, first) by
    the time a caller sees a list of these."""

    model_config = ConfigDict(frozen=True)

    name: str
    quantity: float | None
    unit: str | None
    days_remaining: int
    suggested_action: str
    expiry_source: Literal["estimated", "printed", "derived"] = "estimated"


class MissingIngredientInput(BaseModel):
    """One ingredient one recipe is missing — the shape
    create_grocery_list expects nested under RecipeMissingIngredients.
    Deliberately not mealsight.matching.models.MissingItem: that type
    only carries name and importance (match_ingredients has no reason to
    know quantity/unit), so a caller assembling this input has to look
    quantity/unit back up from the recipe itself (e.g. via
    mealsight.recipe_engine.get_recipe) — that join is the caller's job,
    not this module's."""

    model_config = ConfigDict(frozen=True)

    name: str
    quantity: float | None
    unit: str | None
    importance: Importance
    # Set when the pantry already covers this line by a substitute or a less specific form, so
    # the line is on the list to be seen, not because the user has none of it. None = truly missing.
    covered_note: str | None = None


class RecipeMissingIngredients(BaseModel):
    """One recipe's contribution to a grocery list — the top-level input
    shape for create_grocery_list."""

    model_config = ConfigDict(frozen=True)

    recipe_id: str
    recipe_name: str
    missing_ingredients: list[MissingIngredientInput]
    # The calendar day (YYYY-MM-DD) this recipe is for, when the list belongs to a dated plan. It rides
    # through to each item's needed_on, so a line can say which days it serves.
    day: str | None = None


class GroceryQuantity(BaseModel):
    """One (quantity, unit) pair on a grocery list line. A line has more
    than one of these only when the same ingredient was needed in
    different, non-combinable units across recipes."""

    model_config = ConfigDict(frozen=True)

    quantity: float | None
    unit: str | None


class GroceryListItem(BaseModel):
    """One line on a grocery list: one canonical ingredient, aggregated
    across every recipe that needs it."""

    model_config = ConfigDict(frozen=True)

    name: str
    quantities: list[GroceryQuantity]
    needed_for: list[str]
    importance: Importance
    section: GrocerySection
    is_staple: bool
    verify_note: str | None
    checked: bool = False
    # Present only when EVERY recipe that needs this line has it covered by a substitute or a less
    # specific pantry item. One recipe with none of it makes the line plainly missing: no note.
    covered_note: str | None = None
    # The plan days (YYYY-MM-DD, ascending) this line serves; empty for a list that is not tied to dates.
    needed_on: list[str] = Field(default_factory=list)
    # The quantities as a person would say them ("2 potatoes", "340 g butter (about 1 1/2 cup)"), made by
    # mealsight.pantry.quantity_display. `quantities` stays the exact totals; this is only how they read.
    # None for a line with no stated amount, and for a list saved before this field existed.
    quantity_text: str | None = None
    # The same amount WITHOUT the name ("5 units", "2", "340 g"), for the page to show beside the name.
    amount_text: str | None = None
    # True for a line the user added or edited by hand. Such a line is theirs: it survives a plan replacing
    # the list (see mealsight.pantry.grocery.carry_forward), and the plan never overwrites it.
    manual: bool = False
    # The user added what they bought to the pantry from this line (so it is not offered again).
    stocked: bool = False
    # Put on the list by keeping a recommendation: it stays through plan changes until that recommendation
    # is cooked or dropped (see mealsight.pantry.grocery_kept).
    for_kept: bool = False
    # Ticked as bought, then the confirmed plan changed and no longer needs it. It stays, ticked, so nothing
    # the user said they bought silently vanishes (see mealsight.pantry.grocery.reconcile_plan_list).
    dropped_from_plan: bool = False
    # Ticked as bought, and the plan now needs MORE of it than it did. The tick is kept (it was bought); this
    # says so, so the user checks they have enough. Cleared when they tick or untick the line again.
    quantity_increased: bool = False
    # Put on the list by a change to the confirmed plan, after it was confirmed.
    new_since_confirm: bool = False
    # What is still needed of something the user already bought some of: the line came back with the shortfall
    # (a partial purchase, or a plan that now needs more than was bought). Not new, and not newly needed.
    remainder: bool = False

    @computed_field  # type: ignore[prop-decorator]
    @property
    def assumed_available(self) -> bool:
        """Water and ice: kept in the data, not shown as something to buy (matching.assumed_available).
        A line the user typed themselves is theirs and is never tagged."""
        return not self.manual and is_assumed_available(self.name)


class ReconcileSummary(BaseModel):
    """What updating a confirmed plan's list did to it, by name, so the page can say so. Made when the list is
    updated; never stored."""

    model_config = ConfigDict(frozen=True)

    # Neither bought nor needed any more: taken off the list.
    removed: list[str] = Field(default_factory=list)
    # Ticked as bought but no longer in the plan: kept on the list, marked.
    kept_bought: list[str] = Field(default_factory=list)
    # Already added to the pantry and no longer in the plan: the pantry keeps them; their list line goes.
    in_pantry: list[str] = Field(default_factory=list)
    # Newly needed: added, marked as new since the plan was confirmed.
    added: list[str] = Field(default_factory=list)
    # Bought in part: back on the list with what is still needed. The rest of a purchase, not a new need.
    remainder: list[str] = Field(default_factory=list)
    # Ticked as bought and now needed in a larger quantity: kept ticked, marked.
    increased: list[str] = Field(default_factory=list)


class GroceryListSection(BaseModel):
    model_config = ConfigDict(frozen=True)

    section: GrocerySection
    items: list[GroceryListItem]


class PlanAnswer(BaseModel):
    """What a user did about one plan line, and the need it answered: a line they bought ("bought") or took
    off the list ("declined"). A record answers THAT need and stops applying when the need materially changes
    (see mealsight.pantry.plan_answers). `need` is the line's quantities when it was answered; `at` and
    `evaluated_at` are when, and when the sections it was read from were worked out; `left_plan` is set when a
    later sync found the line gone from the plan, so its coming back is a new need, not the old one."""

    model_config = ConfigDict(frozen=True)

    kind: Literal["bought", "declined"]
    need: list[GroceryQuantity] = Field(default_factory=list)
    at: str
    evaluated_at: str | None = None
    left_plan: bool = False


class GroceryPlanInfo(BaseModel):
    """What a plan-backed grocery list says about the meal plan it came from, so the Grocery page can say so
    and a later edit of the same plan (same plan_id) keeps the ticks."""

    model_config = ConfigDict(frozen=True)

    plan_id: str = Field(max_length=64)
    start_date: str
    end_date: str
    day_count: int
    recipes: list[str] = Field(default_factory=list)
    # Lines the plan needs that the user removed from the list: they stay off it when the plan is edited, and
    # come back only if the user restores or re-adds them. Set by the list, never sent by the plan page.
    dismissed: list[str] = Field(default_factory=list)
    # Lines the plan needs that were bought and added to the pantry, so their list line is gone. Like
    # `dismissed`, they stay off the list when the plan is edited: the pantry already holds them.
    stocked: list[str] = Field(default_factory=list)
    # Which pantry row answered a stocked line, when it is not the line's own name (a line "yeast" bought as
    # "dried yeast sachets"). A stocked line stays off the list only while the pantry still holds the row that
    # answered it (see grocery.stocked_still_held); a line with no entry is answered by a row of its own name.
    stocked_as: dict[str, str] = Field(default_factory=dict)
    # The need each `stocked` / `dismissed` name answered, by name. A name with no entry here was recorded
    # before this existed: it behaves as it always did (a bought line stays off while the pantry holds it, a
    # dismissed line stays off), because the need it answered is unknown.
    answers: dict[str, PlanAnswer] = Field(default_factory=dict)
    # When the sections this list was last synced from were worked out (UTC, ISO). A newer evaluation than an
    # answer already counts what was bought; an older or missing one does not.
    evaluated_at: str | None = None


class GroceryList(BaseModel):
    """A full grocery list, as returned by create_grocery_list and
    get_grocery_list. Section order is always the fixed order in
    mealsight.pantry.grocery.SECTION_ORDER, and only sections with at
    least one item are included."""

    model_config = ConfigDict(frozen=True)

    id: int
    status: str
    created_at: datetime
    sections: list[GroceryListSection]
    # Set when the list was made from a confirmed meal plan; None for a list a recommendation made.
    plan: GroceryPlanInfo | None = None
    # Present only on the answer to updating a confirmed plan's list: what that update changed.
    reconcile: ReconcileSummary | None = None
    # Computed when the list is read, never stored: the plan's stocked lines the pantry no longer holds. They
    # are needed again, so a plan that still needs one makes this list stale (the Grocery page's banner).
    stocked_released: list[str] = Field(default_factory=list)
    # Present only on the answer to a restore (undo): the lines it did NOT put back because they were bought
    # in the meantime (the plan records them as stocked, and the pantry holds them).
    not_restored: list[str] = Field(default_factory=list)


WasteReason = Literal["expired", "spoiled", "didn_t_like", "too_much"]

WasteTimeRange = Literal["this_week", "this_month", "all_time"]


class WasteLogResult(BaseModel):
    """What log_waste returns: the logged row itself, plus what
    happened to the pantry (removal is never skipped — see
    mealsight.pantry.waste's own module docstring for why logging waste
    always deducts from the pantry in the same call), plus an insight
    string once this item has been wasted settings.waste_insight_
    threshold times or more (all-time), else null."""

    model_config = ConfigDict(frozen=True)

    id: int
    item_name: str
    canonical_name: str
    quantity_wasted: float
    unit: str | None
    reason: WasteReason
    logged_at: datetime
    removal: RemovalDetail
    insight: str | None


class MostWastedItem(BaseModel):
    """One line of get_waste_stats' own most_wasted ranking — a
    canonical item, how many times it was logged as wasted within the
    requested time_range, and which reason was cited most often across
    those same entries."""

    model_config = ConfigDict(frozen=True)

    item_name: str
    count: int
    dominant_reason: WasteReason


class WasteTrend(BaseModel):
    """Compares the requested time_range's own count against the
    immediately preceding equivalent period (last week for this_week,
    last calendar month for this_month). change_pct is null — never a
    misleading percentage — whenever either period has fewer than
    mealsight.pantry.waste.MIN_ENTRIES_FOR_TREND entries, or for
    all_time (which has no previous period to compare against at all)."""

    model_config = ConfigDict(frozen=True)

    current_period_count: int
    previous_period_count: int
    change_pct: float | None
    message: str


class WasteStats(BaseModel):
    """What get_waste_stats returns. active_insights is always computed
    all-time, independent of time_range — an insight is a standing
    behavioral flag ("you keep wasting spinach"), not something that
    should reset every week just because the requested window did."""

    model_config = ConfigDict(frozen=True)

    time_range: WasteTimeRange
    total_items_wasted: int
    most_wasted: list[MostWastedItem]
    trend: WasteTrend
    active_insights: list[str]


class EditItemResult(BaseModel):
    """What edit_pantry_item did. `name` is the STORED (canonical) name, which can differ from what the
    user typed: typed_name is what they typed and previous_name what the row was called before. action is
    "merged" when the new name already belonged to another row and the two became one (merged_into_id is
    the survivor)."""

    model_config = ConfigDict(frozen=True)

    action: Literal["updated", "merged", "unchanged"]
    previous_name: str
    typed_name: str | None
    name: str
    merged_into_id: int | None
    item: PantryItem
    # Things this edit did that were not asked for in so many words (a size given to a row with an unknown
    # quantity makes it one container), said so the caller can show them.
    notes: list[str] = Field(default_factory=list)


class DeleteItemOutcome(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: int
    name: str | None
    status: Literal["deleted", "not_found", "failed"]
    error: str | None = None


class DeleteItemsResult(BaseModel):
    """Per-row outcome of a delete by id, so a partial failure is reported row by row and never hidden."""

    model_config = ConfigDict(frozen=True)

    outcomes: list[DeleteItemOutcome]
    deleted_count: int
    not_found_count: int
    failed_count: int


class SuggestionReason(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: Literal["low", "expired", "expiring"]
    text: str


class GrocerySuggestion(BaseModel):
    """A pantry item the user will probably need to buy again, and why. One entry per item, however many
    reasons it has."""

    model_config = ConfigDict(frozen=True)

    name: str
    reasons: list[SuggestionReason]


class KeptRecommendation(BaseModel):
    """The recommendation the user is working toward: which recipe, for how many, and the shopping
    that came with it."""

    model_config = ConfigDict(frozen=True)

    session_id: str = Field(max_length=64)
    recipe_id: str = Field(max_length=64)
    recipe_name: str = Field(max_length=200)
    servings: int | None = Field(default=None, ge=1, le=100)
    # The grocery lines it contributed (canonical names): what "N of M ingredients in your pantry" counts.
    item_names: list[str] = Field(default_factory=list, max_length=100)
    kept_at: datetime | None = None
