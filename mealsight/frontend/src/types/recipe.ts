// Mirrors mealsight/recipe_engine/models.py.

import type { Importance } from '@/types/matching'

export type SubstitutionReason = 'unavailable' | 'allergic' | 'dietary' | 'dislike'

/** A compact recipe listing — what GET /api/recipes/search returns per result. */
export interface RecipeSummary {
  id: string
  name: string
  cuisine: string | null
  meal_type: string | null
  cook_time_minutes: number | null
  dietary_tags: string[]
}

export interface SearchResults {
  results: RecipeSummary[]
  /** How many recipes matched before max_results capped the list. */
  total_matched: number
}

export interface RecipeIngredient {
  name: string
  quantity: number | null
  unit: string | null
  importance: Importance
  raw_measure: string | null
}

/** The full recipe, as returned by GET /api/recipes/{id}. */
export interface RecipeDetail {
  id: string
  name: string
  cuisine: string | null
  meal_type: string | null
  cook_time_minutes: number | null
  difficulty: string | null
  servings_base: number
  dietary_tags: string[]
  ingredients: RecipeIngredient[]
  steps: string[]
  image_url: string | null
}

/**
 * One ingredient after scaling — quantity_display is always a
 * human-readable, already-fraction-formatted string ("1/4", "1 1/2"),
 * never a raw number.
 */
export interface ScaledIngredient {
  name: string
  quantity_display: string | null
  unit: string | null
  importance: Importance
  /** The unit and the name as they read beside this quantity ("2 bunches", "1 Tomato"): the server's one rule. */
  unit_text?: string | null
  name_text?: string | null
  /** Water or ice: not something to buy (see lib/assumedAvailable). */
  assumed_available?: boolean
  /** Extra uses of the same ingredient that could not be added into one quantity ("plus drizzle"). */
  notes?: string[]
}

export interface ScaledRecipe {
  id: string
  name: string
  original_servings: number
  target_servings: number
  scale_factor: number
  ingredients: ScaledIngredient[]
  cook_time_minutes: number | null
  cook_time_adjusted: boolean
  cook_time_note: string | null
}

/**
 * Per-serving nutrition totals. coverage_pct/coverage_note are always
 * present — a total computed from partial ingredient data is always
 * labeled as such, never presented as complete.
 */
export interface NutritionResult {
  recipe_id: string
  servings: number
  /** The six figures are null together when `withheld`: too little of the recipe could be measured. */
  calories: number | null
  protein_g: number | null
  carbs_g: number | null
  fat_g: number | null
  fiber_g: number | null
  sodium_mg: number | null
  /** True when no figure is given (under half the ingredients measured, or a main ingredient left out). */
  withheld?: boolean
  /** True when computed from only some of the ingredients: a floor, shown as "at least". */
  lower_bound?: boolean
  /** Lines counted at a typical size (one onion), not a weight the recipe gave: the figure is an estimate. */
  typical_weights?: string[]
  estimated?: boolean
  /** Every ingredient left out of the sum, the most important first. */
  unmeasured_ingredients?: string[]
  ingredients_covered: number
  ingredients_total: number
  coverage_pct: number
  tags: string[]
  coverage_note: string
}

export interface SubstitutionSuggestion {
  substitute: string
  ratio: string
  flavor_impact: 'minimal' | 'noticeable' | 'significant'
  notes: string | null
}

export interface SubstitutionResult {
  ingredient: string
  reason: SubstitutionReason
  suggestions: SubstitutionSuggestion[]
  excluded_count: number
}

/**
 * One GET /api/recipes/by-ingredients result. match_percentage is the
 * fraction of the SUPPLIED ingredient list this recipe uses — not the
 * recipe's own ingredient coverage — so a recipe using all 3 supplied
 * ingredients scores 1.0 regardless of how many other ingredients it
 * also needs. recipe_ingredient_count is shown for context only.
 * From mode=cookable it is the opposite: the fraction of the RECIPE the
 * supplied items cover, and missing_ingredient_names lists the rest.
 */
export interface ReverseMatchedRecipe {
  id: string
  name: string
  cuisine: string | null
  meal_type: string | null
  cook_time_minutes: number | null
  match_percentage: number
  matched_ingredient_names: string[]
  recipe_ingredient_count: number
  /** mode=cookable only: the recipe's lines the supplied items do not cover. */
  missing_ingredient_names?: string[]
}

export interface ReverseSearchResults {
  results: ReverseMatchedRecipe[]
  total_matched: number
}

/** GET /api/recipes/{id}/scaled: a recipe rebuilt at a serving count. Carries nothing about a pantry. */
export interface ScaledRecipeResponse {
  recipe: RecipeDetail
  scaled: ScaledRecipe
  nutrition: NutritionResult | null
}
