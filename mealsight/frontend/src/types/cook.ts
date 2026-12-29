// Mirrors mealsight/api/routers/cook.py (CookRequest) and history.py
// (RateMealRequest) — the cook-confirmation and rating flows.

import type { MealHistoryEntry } from '@/types/profile'
import type { UserProfile } from '@/types/profile'

export interface CookRequest {
  recipe_id: string
  servings_made: number
  ingredients_used?: string[] | null
  rating?: number | null
  idempotency_key?: string | null
}

export interface DeductedIngredient {
  /** The row was used up: nothing left, or under the floor for a count (COUNT_EXHAUSTED_BELOW, 1/16). */
  used_up?: boolean
  /** Set when the recipe wanted part of something that is not divided (half an egg): what it said. */
  needed_exactly?: number | null
  /** The amount taken off a tracked container rests on a typical size (one onion = 110 g), not a measure. */
  approximate?: boolean
  name: string
  before: number
  after: number
  quantity_removed: number
  /** What the recipe asked for; more than quantity_removed when the pantry held less. */
  quantity_requested: number
  short_by: number
  unit: string | null
  /** A draw from a packaged item's amount: how many containers are still in play, and what they are called. */
  containers_left?: number | null
  /** The row's amounts before and after, as they read beside its unit ("2 bunches" to "1 bunch"), from the server. */
  before_text?: string | null
  after_text?: string | null
  container_unit?: string | null
}

export type SkipReason =
  'not_in_recipe' | 'not_in_pantry' | 'quantity_unknown' | 'unit_mismatch' | 'cannot_convert'

export interface SkippedIngredient {
  name: string
  reason: SkipReason
  /** unit_mismatch only: what the recipe wanted and what the pantry holds, in their own units. */
  recipe_quantity?: number
  recipe_unit?: string | null
  pantry_quantity?: number | null
  pantry_unit?: string | null
  /** cannot_convert only: the other container unit (g or ml) that WOULD convert this line, when there is one. */
  would_work_unit?: 'g' | 'ml' | null
  /**
   * unit_mismatch only, and only when giving the row a container amount WOULD let the line come off it: the row
   * to ask about, and the unit (g or ml) the size is most likely in. Absent when a size would not help.
   */
  pantry_item_id?: number
  pantry_name?: string
  size_unit?: 'g' | 'ml'
  /** Every unit that would work: a size in grams only helps if the recipe's amount can become grams. */
  size_units?: ('g' | 'ml')[]
}

/** POST /api/cook's own response — see cook.py's own module docstring. */
export interface CookResponse {
  meal: MealHistoryEntry
  deducted: DeductedIngredient[]
  skipped: SkippedIngredient[]
  preferences_before: UserProfile | null
  preferences_after: UserProfile | null
  pantry_deduction_error: string | null
  idempotent_replay: boolean
}

export interface RateMealRequest {
  rating: number
}

/** POST /api/history/{meal_id}/rate's own response. */
export interface RateMealResponse {
  meal: MealHistoryEntry
  cuisine_preferences: Record<string, number> | undefined
  protein_preference: string | null | undefined
}
