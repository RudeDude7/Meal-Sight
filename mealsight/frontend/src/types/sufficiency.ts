// Mirrors mealsight/pantry/sufficiency.py: is there enough of what the pantry has? A display signal only.

export type SufficiencyStatus = 'sufficient' | 'short' | 'not_checked'

export interface LineCheck {
  /** The recipe's own name for the line ("Eggs"). */
  name: string
  importance: 'critical' | 'important' | 'optional' | string
  status: SufficiencyStatus
  need: number | null
  have: number | null
  unit: string | null
  /** short: the backend's own "Eggs: have 1 of 3". not_checked: why, in a few words. */
  note: string | null
}

/**
 * What was checked for one recipe at one serving count, for the lines the pantry matched. It never changes
 * whether a recipe can be cooked: a short line is shown, not blocked on.
 */
export interface Sufficiency {
  servings: number
  checked_count: number
  not_checked_count: number
  short: LineCheck[]
  not_checked: LineCheck[]
}
