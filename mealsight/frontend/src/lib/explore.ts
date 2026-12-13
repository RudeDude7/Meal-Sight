import type { ExploreResult } from '@/types/recommendation'

/** How many ranked ingredients to show before "Show all". */
export const INGREDIENTS_SHOWN = 12

/** "eggs", "eggs and sugar", "eggs, sugar and flour". */
export function listNames(names: string[]): string {
  if (names.length <= 1) return names.join('')
  return `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`
}

export interface Transition {
  /** Recipes that became cookable since the previous answer, and ones that stopped being cookable. */
  opened: string[]
  closed: string[]
}

/** What changed between two answers, so the change is shown and not just a list that quietly updates. */
export function transitionBetween(previous: ExploreResult | null, next: ExploreResult): Transition {
  const before = new Set((previous?.cookable ?? []).map((r) => r.recipe_id))
  const after = new Set(next.cookable.map((r) => r.recipe_id))
  return {
    opened: next.cookable.filter((r) => !before.has(r.recipe_id)).map((r) => r.name),
    closed: (previous?.cookable ?? []).filter((r) => !after.has(r.recipe_id)).map((r) => r.name),
  }
}

/** The headline sentence for an answer. */
export function headline(result: ExploreResult): string {
  if (result.ticked.length === 0) {
    return 'Nothing is cookable with what you have. Tick ingredients to see what would open up.'
  }
  // A long selection ("Tick all") is counted, not listed.
  const having =
    result.ticked.length > 4
      ? `these ${result.ticked.length} ingredients`
      : listNames(result.ticked)
  if (result.cookable.length === 0) {
    return `With ${having}, still nothing is cookable.`
  }
  const n = result.cookable.length
  return `With ${having}, ${n} ${n === 1 ? 'recipe becomes' : 'recipes become'} cookable.`
}

/** The unlock caption on an ingredient row. */
export function unlockCaption(unlocksAlone: number, neededBy: number): string {
  if (unlocksAlone > 0) {
    return `unlocks ${unlocksAlone} on its own`
  }
  return `unlocks none on its own · needed by ${neededBy} ${neededBy === 1 ? 'recipe' : 'recipes'}`
}
