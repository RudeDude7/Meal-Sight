import { describe, expect, it } from 'vitest'

import {
  capRolledPast,
  regenerateSpecs,
  rerollSummary,
  rolledPastAfter,
  ROLLED_PAST_LIMIT,
  sanitizeStoredPlan,
} from '@/lib/planState'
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
const leftover = (i: number, source: number): MealPlanDay =>
  ({
    state: 'leftover',
    day_index: i,
    date: `2026-12-${15 + i}`,
    locked: false,
    source_index: source,
  }) as MealPlanDay
const unfilled = (i: number): MealPlanDay => ({
  state: 'unfilled',
  day_index: i,
  date: `2026-12-${15 + i}`,
  locked: false,
  reason: 'None fit.',
})

describe('the memory of what re-rolls showed', () => {
  it('keeps each recipe once, the most recently rolled away from, and never more than the cap', () => {
    expect(capRolledPast(['a', 'b', 'a', 'c'])).toEqual(['b', 'a', 'c'])
    const many = Array.from({ length: ROLLED_PAST_LIMIT + 25 }, (_, i) => `r${i}`)
    const kept = capRolledPast(many)
    expect(kept).toHaveLength(ROLLED_PAST_LIMIT)
    expect(kept[0]).toBe('r25') // the oldest 25 were forgotten
    expect(kept.at(-1)).toBe(`r${ROLLED_PAST_LIMIT + 24}`)
  })

  it('adds what a re-roll replaced, or starts again with only that when the memory ran out', () => {
    expect(rolledPastAfter(['a', 'b'], ['c', 'd'], false)).toEqual(['a', 'b', 'c', 'd'])
    expect(rolledPastAfter(['a', 'b'], ['c', 'd'], true)).toEqual(['c', 'd'])
  })

  it('is stored with the plan, and a plan stored without it loads with none', () => {
    const base = {
      version: 1,
      settings: { startDate: '2026-12-15' },
      plan: { start_date: '2026-12-15', days: [planned(0)] },
      locks: [],
    }
    expect(sanitizeStoredPlan({ ...base, rolledPast: ['r9', 4, 'r8'] })?.rolledPast).toEqual([
      'r9',
      'r8',
    ])
    expect(sanitizeStoredPlan(base)?.rolledPast).toEqual([])
  })
})

describe('what a re-roll would do, and why when nothing', () => {
  it('counts the days it will change, apart from locked and held ones', () => {
    const p = plan([planned(0), leftover(1, 0), planned(2), planned(3)])
    expect(rerollSummary(p, [2])).toMatchObject({ locked: 1, rerollable: 1, held: 1, reason: null })
    expect(regenerateSpecs(p, [2]).map((s) => s.state)).toEqual([
      'locked',
      'leftover',
      'locked',
      'open',
    ])
  })

  it('a day nothing could fill is retried by a re-roll, so it counts', () => {
    const p = plan([planned(0), unfilled(1)])
    expect(rerollSummary(p, [0])).toMatchObject({ locked: 1, rerollable: 1, reason: null })
  })

  it('gives a reason for each way of having nothing to do', () => {
    expect(rerollSummary(plan([planned(0), planned(1)]), [0, 1]).reason).toContain(
      'every cooking day is locked.',
    )
    expect(rerollSummary(plan([planned(0), leftover(1, 0)]), []).reason).toContain('has leftovers')
    expect(rerollSummary(plan([planned(0), leftover(1, 0), planned(2)]), [2]).reason).toContain(
      'locked or has leftovers',
    )
    expect(
      rerollSummary(plan([{ state: 'off', day_index: 0, date: '2026-12-15', locked: false }]), [])
        .reason,
    ).toContain('no cooking day')
  })
})
