import type { RecommendationResult } from '@/types/recommendation'

/** A photo that left two or fewer recipes cookable... */
export const THIN_COOKABLE_MAX = 2
/** ...into a pantry of this many items or fewer is a thin one. A stocked pantry holds more than this. */
export const THIN_PANTRY_MAX = 30

/**
 * Whether to tell a person that a fridge shelf alone rarely covers a whole recipe. Only after a PHOTO (a text
 * request is not a shelf), only when little or nothing is cookable, and only while the pantry is still small:
 * a well-stocked pantry that finds nothing has a different reason, and this advice would be wrong for it.
 */
export function showCupboardPrompt(result: RecommendationResult): boolean {
  if (!result.pantry_update) return false
  const cookable = result.cookable_count ?? 0
  const held = result.pantry_count ?? 0
  return cookable <= THIN_COOKABLE_MAX && held <= THIN_PANTRY_MAX
}
