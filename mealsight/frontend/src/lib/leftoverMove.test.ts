import { describe, expect, it } from 'vitest'

import { leftoverChoice, leftoverSpecs, moveLeftoverSpecs } from '@/lib/planState'
import type { LeftoverOption, MealPlanDay, MealPlanResult, PlannedDay } from '@/types/mealPlan'

function planned(i: number, extra: Partial<PlannedDay> = {}): PlannedDay {
  return {
    state: 'planned',
    day_index: i,
    date: `2026-12-${15 + i}`,
    locked: false,
    recipe_id: `r${i}`,
    recipe_name: `Recipe ${i}`,
    cuisine: null,
    protein_type: null,
    servings: 2,
    match_score: 0.8,
    can_cook: true,
    uses_expiring_ingredient_names: [],
    expiring_uses: [],
    missing_ingredient_names: [],
    shared_missing_ingredient_names: [],
    cuisine_repeat_forced: false,
    restriction_conflicts: [],
    ...extra,
  }
}
const left = (i: number, source: number): MealPlanDay =>
  ({
    state: 'leftover',
    day_index: i,
    date: `2026-12-${15 + i}`,
    locked: false,
    source_index: source,
  }) as MealPlanDay
const plan = (days: MealPlanDay[]): MealPlanResult =>
  ({ days, start_date: '2026-12-15' }) as MealPlanResult
const leftoversOf = (
  specs: { state: string; source_index?: number | null }[],
  source: number,
): number[] =>
  specs.flatMap((s, i) => (s.state === 'leftover' && s.source_index === source ? [i] : []))

describe('moving a leftover day is not adding one', () => {
  const p = plan([planned(0, { servings: 4, portions: 2 }), planned(1), left(2, 0), planned(3)])

  it('moves: the old day is planned again, the new day eats the same cook, and the cook still has ONE leftover day', () => {
    const specs = moveLeftoverSpecs(p, 2, 3)

    expect(specs[2]).toEqual({ state: 'open' })
    expect(specs[3]).toEqual({ state: 'leftover', source_index: 0 })
    expect(leftoversOf(specs, 0)).toEqual([3])
    expect(specs[0]).toMatchObject({ state: 'locked', recipe_id: 'r0', servings: 2 }) // the cook is as it was
    expect(specs[1]).toMatchObject({ state: 'locked', recipe_id: 'r1' })
  })

  it('adding is the other thing: the old leftover day stays and the cook gains a second', () => {
    expect(leftoversOf(leftoverSpecs(p, 0, 3), 0)).toEqual([2, 3])
  })
})

describe('what the page says about where leftovers can go, with the locks it has now', () => {
  const options: LeftoverOption[] = [
    { day_index: 1, date: '2026-12-16', replaces: 'A' },
    { day_index: 2, date: '2026-12-17', replaces: 'B' },
    { day_index: 3, date: '2026-12-18', replaces: null },
  ]

  it('offers every day that is not locked, with no reason', () => {
    expect(leftoverChoice(options, null, [2])).toEqual({
      options: [options[0], options[2]],
      reason: null,
    })
  })

  it('when the locks take every day, says so and names the days', () => {
    const choice = leftoverChoice(options, null, [1, 2, 3])
    expect(choice.options).toEqual([])
    expect(choice.reason).toContain('Every day it could feed is locked')
    expect(choice.reason).toContain('Wed Dec 16, Thu Dec 17, Fri Dec 18')
  })

  it('is right again when a lock is lifted, from the same list, with no new answer from the server', () => {
    expect(leftoverChoice(options, null, [1, 2, 3]).reason).not.toBeNull()
    const lifted = leftoverChoice(options, null, [1, 3])
    expect(lifted.options).toEqual([options[1]])
    expect(lifted.reason).toBeNull()
  })

  it('names only the locked days among those it could have fed, not every day of the plan', () => {
    const choice = leftoverChoice([options[0]!], null, [1, 2])
    expect(choice.reason).toContain('(Wed Dec 16)')
    expect(choice.reason).not.toContain('Thu Dec 17')
  })

  it('with nothing to offer even before locks, gives the server’s reason, or none', () => {
    expect(leftoverChoice([], 'No later day in this plan.', [1])).toEqual({
      options: [],
      reason: 'No later day in this plan.',
    })
    expect(leftoverChoice(undefined, undefined, [])).toEqual({ options: [], reason: null })
  })
})
