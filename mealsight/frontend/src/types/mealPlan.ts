// Mirrors mealsight.agent.meal_planner's own plain-dict result shape
// (there is no dedicated pydantic model for it — see that module's own
// docstring on why the composite result stays a plain dict) and
// mealsight.planning.models.DayAssignment.

import type { GroceryList } from '@/types/pantry'
import type { Sufficiency } from '@/types/sufficiency'

/** What the user has settled about one day: locked keeps a recipe, off cooks nothing, open is (re)chosen. */
export interface PlanDaySpec {
  state: 'open' | 'locked' | 'off' | 'done' | 'leftover'
  recipe_id?: string | null
  recipe_name?: string | null
  /** leftover only: the earlier day this one eats from. */
  source_index?: number | null
  /**
   * What this day was planned for, so a day the user fixed keeps its own figure when the plan's default changes.
   * A locked day: portions per eating day. A cooked day: the servings the meal history recorded. Absent, the
   * day takes the plan's servings.
   */
  servings?: number | null
  /** A cooked day: what it was missing when it was cooked (a cook only takes off what the pantry holds). */
  still_needed?: string[]
}

export interface MealPlanRequest {
  days: number
  servings: number
  dietary_restrictions?: string[]
  max_cook_time_minutes?: number
  /** Hard exclusions: a recipe containing one is never planned. */
  avoid_ingredients?: string[]
  /** Soft: skipped while enough other recipes remain (the profile's dislikes). */
  disliked_ingredients?: string[]
  /** The viewer's IANA timezone, so "today" and expiry are counted on the calendar the Pantry page shows. */
  timezone?: string
  /** Day 0, YYYY-MM-DD. Day i is always start_date + i days. Omitted: today in `timezone`. */
  start_date?: string
  /** One per day when re-planning an existing plan. */
  day_specs?: PlanDaySpec[]
  /** Recipes the open days must not choose: what a swap or re-roll is replacing. */
  exclude_recipe_ids?: string[]
  /** Recipes earlier plans showed, with the day each was made, so this plan varies from them. */
  /** False for a swap or re-roll, which must fail and leave the plan as it was; true (the default) otherwise. */
  allow_partial?: boolean
  recently_planned?: { recipe_id: string; shown_on: string }[]
  /** The days the user has locked: never turned into leftovers (the server refuses it, and does not offer them). */
  pinned_days?: number[]
  /** A what-if, read only: evaluate as though these pantry rows were gone (nothing is removed). */
  without_pantry_item_ids?: number[]
}

interface PlanDayBase {
  day_index: number
  /** YYYY-MM-DD: start_date + day_index, computed once on the server. */
  date: string
}

export interface ExpiringUse {
  name: string
  /** The day it runs out, YYYY-MM-DD. */
  expires_on: string
}

/** A later day that could become leftovers of a cook day, as the server offers it. */
export interface LeftoverOption {
  day_index: number
  date: string
  /** The recipe that day has now, which choosing it would replace; null when nothing would be lost. */
  replaces: string | null
}

/** A line the pantry covers at the start of the plan that the days before this one have already used up. */
export interface RunsOut {
  name: string
  need: number
  /** What is left after the earlier days. */
  left: number
  short_by: number
  unit: string | null
  /** What the recipe says, when `need` is the next whole one up because the line is not divided (an egg). */
  exact_need?: number | null
  /** `need` rests on a typical size, not a measure the recipe gave. */
  approximate?: boolean
  /** The earlier days (indexes) that took from the same pantry row. */
  used_by: number[]
}

export interface PlannedDay extends PlanDayBase {
  state: 'planned'
  /** True when the server was told to keep this recipe (a lock, or a day left alone while another changed). */
  locked: boolean
  recipe_id: string
  recipe_name: string
  cuisine: string | null
  protein_type: string | null
  servings: number
  match_score: number
  /** Cookable from the pantry AND with what the days before it leave (false when something runs out). */
  can_cook: boolean
  /**
   * The later days that may become this day's leftovers, from the same rule the server enforces
   * (mealsight/planning/leftovers.py): after it, within three days, not locked, cooked or already leftovers.
   */
  leftover_options?: LeftoverOption[]
  /** Why there are none, in words, when it is worth saying. */
  leftover_reason?: string | null
  /** What earlier days have used up that this one needs; empty when nothing does. */
  runs_out?: RunsOut[]
  /** What runs out once every day is cooked, the days waiting on a purchase included: what to buy for the whole plan. */
  runs_out_when_cooked?: RunsOut[]
  uses_expiring_ingredient_names: string[]
  expiring_uses: ExpiringUse[]
  missing_ingredient_names: string[]
  /** Missing ingredients this day shares with at least one EARLIER day — the direct proof the overlap optimization did something. */
  shared_missing_ingredient_names: string[]
  cuisine_repeat_forced: boolean
  /** Ways a kept recipe clashes with the current settings ("not vegetarian"). It is kept and flagged, never dropped. */
  restriction_conflicts: string[]
  /** Is there enough of what you have for this day, at the plan's servings? Display only. */
  sufficiency?: Sufficiency | null
  /** What the kitchen makes that day: `portions` times one more for each leftover day eating from it. */
  portions?: number
  /** The dates that eat this cook's leftovers (empty when none): a planning note, never an inventory row. */
  leftover_days?: string[]
  /** Set when a recipe you cooked, were recommended or were shown in a plan recently was chosen anyway. */
  seen_note?: string | null
  /** Set when you have never cooked on this weekday in the history window: an offer to skip, never imposed. */
  skip_suggested?: string
}

export interface OffDay extends PlanDayBase {
  state: 'off'
  locked: false
}

/** A kept recipe that no longer exists in the recipe database. */
export interface UnavailableDay extends PlanDayBase {
  state: 'unavailable'
  locked: true
  recipe_id: string | null
  recipe_name: string | null
  reason: string
}

/** A day that was cooked: it keeps its place and its recipe, and asks nothing more of the pantry or the list. */
export interface DoneDay extends PlanDayBase {
  state: 'done'
  locked: true
  recipe_id: string | null
  recipe_name: string | null
  cuisine: string | null
  servings: number
  /**
   * What the day was missing when it was cooked and nobody has bought since: not used from stock and not bought,
   * so it is still on the shopping list.
   */
  still_needed?: string[]
}

/** A day no recipe could fill under the current settings (only in a partial plan). */
export interface UnfilledDay extends PlanDayBase {
  state: 'unfilled'
  locked: false
  reason: string
}

/** Nothing to cook: this day eats the leftovers of an earlier day's cook. */
export interface LeftoverDay extends PlanDayBase {
  /** Where this day's leftovers could be moved to (the server's list, which leaves the user's locks to the page). */
  move_options?: LeftoverOption[]
  /** Why there is nowhere to move them, in words, when there is not. */
  move_reason?: string | null
  state: 'leftover'
  locked: false
  source_index: number
  source_date: string
  recipe_id: string
  recipe_name: string
  cuisine: string | null
  /** Portions eaten that day (the plan's servings). */
  servings: number
}

export type MealPlanDay = PlannedDay | OffDay | UnavailableDay | DoneDay | UnfilledDay | LeftoverDay

/** One change to the settings that would fill the days that cannot be filled now (each was tried). */
export interface Relaxation {
  change: string
  kind: 'max_cook_time' | 'restriction' | 'avoid'
  value: string | null
  fills_days: number
  of_days: number
}

export interface UnlockStep {
  name: string
  importance: string
  /** Water or ice: not something to buy (see lib/assumedAvailable). */
  assumed_available?: boolean
  /** The recipes this purchase makes cookable that were not already, given the earlier steps. */
  unlocks: string[]
}

/** The fewest things to buy to cook the days that cannot be cooked from the pantry as it is. */
export interface Unlock {
  steps: UnlockStep[]
  recipes: number
  cookable_before: number
  cookable_after: number
  complete: boolean
}

export interface Readiness {
  planned_days: number
  cookable_days: number
  needs_shopping_days: number[]
  unlock?: Unlock
}

export interface SkipDays {
  enough_history: boolean
  meals_logged: number
  weeks_covered: number
  window_days: number
  min_meals: number
  min_weeks: number
  never_cooked: string[]
}

/** A to-buy line more than one day needs, with the days. */
export interface SharedIngredient {
  name: string
  /** YYYY-MM-DD, ascending. */
  days: string[]
  /** True when the pantry only covers it by a substitute (it is still on the list, with a note). */
  covered: boolean
}

/** An ingredient the pantry already covers, with the days that use it. */
export interface AlreadyHave {
  name: string
  days: string[]
}

export interface WeekNutritionDay {
  date: string
  recipe_name: string
  leftover: boolean
  /** Share of the recipe's ingredients with nutrition data, 0 to 100; null when there is no result at all. */
  coverage_pct: number | null
  /** Why this day has no figure at all (in words, naming the ingredients), or null when it has one. */
  withheld_reason?: string | null
}

export type NutritionConfidence = 'complete' | 'partial' | 'poor' | 'none'

export interface MealPlanNutritionSummary {
  /** Absent in a plan stored before the weekly summary carried coverage. */
  confidence?: NutritionConfidence
  per?: string
  eating_days?: number
  cooking_days?: number
  complete_days?: number
  partial_days?: number
  no_data_days?: number
  week_coverage?: number
  /** Average over only the days with complete data (partial and poor weeks); null when there is none. */
  average_per_complete_day?: Record<string, number> | null
  days?: WeekNutritionDay[]
  total_calories: number
  total_protein_g: number
  total_carbs_g: number
  total_fat_g: number
  total_fiber_g: number
  total_sodium_mg: number
  days_with_nutrition: number
  /** Days whose recipe had too little measurable to give any figure. */
  no_figure_days?: number
  days_total: number
  coverage_note: string
}

export interface MealPlanResult {
  /** Services this plan could do without but could not reach: said to the user, not hidden. */
  service_notices?: string[]
  days: MealPlanDay[]
  start_date: string
  today: string
  timezone: string
  /** A short digest of the usable pantry when this was computed: a stored plan compares it to tell whether the pantry changed. */
  /** To-buy lines used on more than one day, most-shared first. */
  shared_ingredients: SharedIngredient[]
  /** How many fewer lines are bought than if every day bought its own. */
  purchases_saved: number
  already_have: AlreadyHave[]
  pantry_fingerprint: string
  pantry_size: number
  grocery_list: GroceryList | null
  total_distinct_ingredients: number
  /** When this plan was worked out against the pantry (UTC, ISO). Absent on a plan saved before it existed. */
  evaluated_at?: string
  shared_ingredient_count: number
  nutrition_summary: MealPlanNutritionSummary
  wall_clock_seconds: number
  trace_id: string
  /** 'partial' when some days could not be filled at all under the settings. */
  plan_status?: 'complete' | 'partial'
  unfilled_days?: { day_index: number; date: string }[]
  relaxations?: Relaxation[]
  readiness?: Readiness
  /** Leftover days that went back to cook days because the day they ate from was removed. */
  leftover_notices?: string[]
  skip_days?: SkipDays
}

/** One recipe the swap picker offers for a day. */
export interface PlanOption {
  recipe_id: string
  name: string
  cuisine: string | null
  cook_time_minutes: number | null
  /** 0 to 1: how much of the recipe the pantry covers. */
  match_score: number
  can_cook: boolean
  protein_type: string | null
  /** How many ingredients would have to be bought. */
  missing_count: number
}

/** POST /api/meal-plan/options: every recipe eligible for a day, cookable first. */
export interface PlanOptionsResponse {
  options: PlanOption[]
  /** How many recipes passed the plan's settings before the ones already in the plan were removed. */
  considered: number
}
