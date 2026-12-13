import type { InteractionRecord } from '@/types/profile'

/** The line where every recorded recommendation switches from the recipe to the verdict about it. */
const VERDICT_MARKER = /^Ingredient match:/m

export interface RecordedResponse {
  /** What MealSight said about the choice then: match, what was missing, substitutes, grocery list, reasons. */
  verdict: string
  /** True when the stored text started with the recipe itself (ingredients and steps) that precedes it. */
  hadRecipeText: boolean
}

/**
 * Splits the stored final_response where the recipe ends and the verdict begins. The recipe half can be
 * rebuilt from the recipe database; the verdict half cannot, so it is the part shown as recorded. A
 * response with no such marker (a run that found nothing cookable, say) is shown whole.
 */
export function splitRecordedResponse(text: string): RecordedResponse {
  const match = VERDICT_MARKER.exec(text)
  if (!match || match.index === 0) return { verdict: text.trim(), hadRecipeText: false }
  return { verdict: text.slice(match.index).trim(), hadRecipeText: true }
}

/** The serving count the request was made for, or null when it was not recorded. */
export function recordedServings(
  constraints: InteractionRecord['merged_constraints'],
): number | null {
  const value = constraints?.servings
  return typeof value === 'number' && Number.isInteger(value) && value > 0 ? value : null
}

/** "2 servings · up to 45 min · vegetarian": the constraints the request carried, in plain words. */
export function constraintSummary(constraints: InteractionRecord['merged_constraints']): string[] {
  if (!constraints) return []
  const parts: string[] = []
  const servings = recordedServings(constraints)
  if (servings) parts.push(`${servings} serving${servings === 1 ? '' : 's'}`)
  const minutes = constraints.max_cook_time_minutes
  if (typeof minutes === 'number') parts.push(`up to ${minutes} min`)
  for (const key of ['dietary_restrictions', 'avoid_ingredients', 'avoid_dishes'] as const) {
    const list = constraints[key]
    if (Array.isArray(list) && list.length > 0) {
      const label = key === 'dietary_restrictions' ? '' : 'no '
      parts.push(...list.map((item) => `${label}${String(item)}`))
    }
  }
  for (const key of [
    'cuisine_preference',
    'protein_preference',
    'occasion',
    'mood_or_preference',
  ]) {
    const value = constraints[key]
    if (typeof value === 'string' && value) parts.push(value)
  }
  return parts
}
