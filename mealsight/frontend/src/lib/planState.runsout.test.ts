import { describe, expect, it } from 'vitest'

import { runsOutNotes } from '@/lib/planState'
import type { MealPlanResult } from '@/types/mealPlan'

const plan = (runs: Record<string, unknown>): MealPlanResult =>
  ({
    days: [
      {
        state: 'planned',
        day_index: 1,
        date: '2026-12-29',
        runs_out_when_cooked: [
          { name: 'Eggs', left: 0, short_by: 1, unit: null, used_by: [0], ...runs },
        ],
      },
      { state: 'planned', day_index: 0, date: '2026-12-28' },
    ],
  }) as unknown as MealPlanResult

describe('what runs out, in words', () => {
  it('says why a whole egg is needed when the recipe says half', () => {
    const [note] = runsOutNotes(plan({ need: 1, exact_need: 0.5 }))
    expect(note?.sentence).toBe(
      'Eggs runs out on Tue Dec 29: it needs 1 (the recipe says 1/2, and eggs are not split) and 0 are left after Mon Dec 28.',
    )
  })
  it('says nothing extra for a divisible line', () => {
    const [note] = runsOutNotes(plan({ name: 'Tomato', need: 0.25, left: 0.125 }))
    expect(note?.sentence).toBe(
      'Tomato runs out on Tue Dec 29: it needs 1/4 and 1/8 is left after Mon Dec 28.',
    )
  })
})
