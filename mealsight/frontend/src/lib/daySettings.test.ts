import { describe, expect, it } from 'vitest'

import { toRequest, settingsFromProfile } from '@/lib/planSettings'
import { EMPTY_PROFILE } from '@/lib/browserProfile'
import { cookableOnlySpecs, markCooked, portionsOf, refreshSpecs, specsFor } from '@/lib/planState'
import type { MealPlanDay, MealPlanResult, PlannedDay } from '@/types/mealPlan'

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
const plan = (days: MealPlanDay[]): MealPlanResult =>
  ({ days, start_date: '2026-12-15' }) as MealPlanResult

describe('a kept day carries its own servings', () => {
  it('a locked day sends the portions it was planned for, not the plan number', () => {
    const p = plan([planned(0, { portions: 3, servings: 3 }), planned(1)])
    expect(specsFor(p)[0]).toMatchObject({ state: 'locked', servings: 3 })
  })

  it('a day a leftover day eats from sends its portions, not the doubled cook', () => {
    expect(
      portionsOf(planned(0, { portions: 2, servings: 4, leftover_days: ['2026-12-16'] })),
    ).toBe(2)
  })

  it('a plan stored before the figure was sent works it back from what the cook makes', () => {
    expect(portionsOf(planned(0, { servings: 4, leftover_days: ['2026-12-16'] }))).toBe(2)
    expect(portionsOf(planned(0, { servings: 6, leftover_days: ['a', 'b'] }))).toBe(2)
    expect(portionsOf(planned(0, { servings: 3 }))).toBe(3)
  })

  it('a cooked day sends what was made', () => {
    const done = {
      state: 'done',
      day_index: 0,
      date: '2026-12-15',
      locked: true,
      recipe_id: 'r0',
      recipe_name: 'Recipe 0',
      cuisine: null,
      servings: 5,
    } as MealPlanDay
    expect(refreshSpecs(plan([done]))[0]).toMatchObject({ state: 'done', servings: 5 })
  })

  it('a day being re-chosen sends no figure, so it takes the default', () => {
    expect(specsFor(plan([planned(0)]), { open: [0] })[0]).toEqual({ state: 'open' })
  })

  it('markCooked shows the history figure, and leaves the plan number out of it', () => {
    const p = plan([planned(0), planned(1)])
    expect(markCooked(p, 0, 5).days[0]).toMatchObject({ state: 'done', servings: 5 })
    expect(markCooked(p, 0).days[0]).toMatchObject({ state: 'done', servings: 2 })
  })
})

describe('a plan keeps its own start date', () => {
  const settings = settingsFromProfile(EMPTY_PROFILE, '2027-02-01')

  it('re-planning sends the plan’s date; a new plan sends the form’s', () => {
    expect(toRequest(settings, { startDate: '2026-12-15' }).start_date).toBe('2026-12-15')
    expect(toRequest(settings).start_date).toBe('2027-02-01')
  })
})

describe('the smaller plan and locked days', () => {
  const p = plan([
    planned(0),
    planned(1, { can_cook: false, missing_ingredient_names: ['cabbage'] }),
    planned(2, { can_cook: false, missing_ingredient_names: ['rice'] }),
  ])

  it('turns every shopping day off unless the user said to keep it', () => {
    expect(cookableOnlySpecs(p).map((s) => s.state)).toEqual(['locked', 'off', 'off'])
    expect(cookableOnlySpecs(p, [1]).map((s) => s.state)).toEqual(['locked', 'locked', 'off'])
  })
})
