import type { KeepRequest } from '@/api/kept'
import { shoppableSections } from '@/lib/assumedAvailable'
import type { RecommendationResult } from '@/types/recommendation'

/**
 * What keeping this recommendation would keep, or null when there is nothing to keep (nothing to buy, or no recipe to
 * name). A cookable recommendation can be kept too, when it still has things to buy: the Cook button stays where it
 * is, and keeping just brings the shopping onto the list and tracks it. For a run that found nothing cookable it is the
 * closest recipe, the one the grocery list was made for.
 */
export function keepRequestFor(
  result: RecommendationResult,
  sessionId: string,
): Omit<KeepRequest, 'replace'> | null {
  const sections = shoppableSections(result.grocery_list?.sections ?? [])
  if (!sections.some((s) => s.items.length > 0)) return null
  const available = result.top_recommendation?.available === true
  const recipeId = available
    ? result.top_recommendation?.recipe_id
    : result.closest_recipe?.recipe_id
  const name = available ? result.scaled_recipe?.name : result.closest_recipe?.name
  if (!recipeId || !name) return null
  return {
    session_id: sessionId,
    recipe_id: recipeId,
    recipe_name: name,
    servings: available ? (result.scaled_recipe?.target_servings ?? null) : null,
    sections,
  }
}

/** "3 days ago" for a commitment, or null when it is recent: after a week it is worth saying out loud. */
export const STALE_AFTER_DAYS = 7
