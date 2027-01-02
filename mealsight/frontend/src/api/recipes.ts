import { apiRequest } from '@/api/client'
import type {
  RecipeDetail,
  ReverseSearchResults,
  ScaledRecipeResponse,
  SearchResults,
} from '@/types/recipe'

export interface SearchRecipesParams {
  dietary_filters?: string[]
  max_cook_time?: number
  cuisine?: string
  meal_type?: string
  max_results?: number
}

/** GET /api/recipes/search */
export async function searchRecipes(
  params: SearchRecipesParams = {},
  signal?: AbortSignal,
): Promise<SearchResults> {
  return apiRequest<SearchResults>('/api/recipes/search', { query: { ...params }, signal })
}

/** GET /api/recipes/{id} */
export async function getRecipe(recipeId: string, signal?: AbortSignal): Promise<RecipeDetail> {
  return apiRequest<RecipeDetail>(`/api/recipes/${encodeURIComponent(recipeId)}`, { signal })
}

/**
 * GET /api/recipes/by-ingredients?mode=cookable: the recipes a whole pantry can cook, ranked by how much of
 * each RECIPE the pantry covers. No bar is sent: the server applies the matcher's own "can cook" rule, so
 * this agrees with Home. (getRecipeByIngredients below scores a SHORT list; on a pantry of 100 items its
 * 0.6 bar can never be reached, which is why the pantry button does not use it.)
 */
export async function getCookableRecipes(
  ingredients: string[],
  signal?: AbortSignal,
): Promise<ReverseSearchResults> {
  return apiRequest<ReverseSearchResults>('/api/recipes/by-ingredients', {
    query: { ingredients, mode: 'cookable' },
    signal,
  })
}

/** GET /api/recipes/by-ingredients — the recipes that use a SHORT list of ingredients ("recipes using onion"). */
export async function getRecipeByIngredients(
  ingredients: string[],
  minimumMatchPercentage = 0.6,
  signal?: AbortSignal,
): Promise<ReverseSearchResults> {
  return apiRequest<ReverseSearchResults>('/api/recipes/by-ingredients', {
    query: { ingredients, minimum_match_percentage: minimumMatchPercentage },
    signal,
  })
}

/** GET /api/recipes/{id}/scaled: the recipe, scaled ingredients and nutrition at a serving count. */
export async function getScaledRecipe(
  recipeId: string,
  servings: number | null,
  signal?: AbortSignal,
): Promise<ScaledRecipeResponse> {
  return apiRequest<ScaledRecipeResponse>(`/api/recipes/${encodeURIComponent(recipeId)}/scaled`, {
    query: servings ? { servings } : {},
    signal,
  })
}

/** What cooking a recipe now would meet, against the pantry as it is (the same match a recommendation uses). */
export interface PantryCheck {
  pantry_count: number
  can_cook: boolean
  missing_ingredient_names: string[]
  assumed_staples: string[]
}

export async function getPantryCheck(recipeId: string, signal?: AbortSignal): Promise<PantryCheck> {
  return apiRequest<PantryCheck>(`/api/recipes/${encodeURIComponent(recipeId)}/pantry-check`, {
    signal,
  })
}
