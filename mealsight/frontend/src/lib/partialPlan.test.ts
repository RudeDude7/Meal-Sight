import { beforeEach, describe, expect, it } from 'vitest'

import { EMPTY_PROFILE } from '@/lib/browserProfile'
import { applyRelaxation, settingsFromProfile } from '@/lib/planSettings'
import {
  cookableOnlySpecs,
  loadSeenRecipes,
  refreshSpecs,
  rememberPlan,
  SEEN_STORAGE_KEY,
  shoppingDays,
} from '@/lib/planState'
import type { MealPlanDay, MealPlanResult, PlannedDay } from '@/types/mealPlan'

function planned(i: number, canCook: boolean): PlannedDay {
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
    can_cook: canCook,
    uses_expiring_ingredient_names: [],
    expiring_uses: [],
    missing_ingredient_names: canCook ? [] : ['saffron'],
    shared_missing_ingredient_names: [],
    cuisine_repeat_forced: false,
    restriction_conflicts: [],
  }
}

const unfilled = (i: number): MealPlanDay => ({
  state: 'unfilled',
  day_index: i,
  date: `2026-12-${15 + i}`,
  locked: false,
  reason: 'No recipe fits.',
})

const plan = (days: MealPlanDay[]): MealPlanResult =>
  ({ days, start_date: '2026-12-15' }) as MealPlanResult

describe('the smaller version of a partial plan', () => {
  const p = plan([planned(0, true), planned(1, false), planned(2, true), unfilled(3)])

  it('lists the days that need shopping or could not be filled', () => {
    expect(shoppingDays(p)).toEqual([1, 3])
  })

  it('turns exactly those days off (the existing day-off state) and keeps the rest', () => {
    expect(cookableOnlySpecs(p)).toEqual([
      { state: 'locked', recipe_id: 'r0', recipe_name: 'Recipe 0', servings: 2 },
      { state: 'off' },
      { state: 'locked', recipe_id: 'r2', recipe_name: 'Recipe 2', servings: 2 },
      { state: 'off' },
    ])
  })

  it('tries an unfilled day again when the plan is merely re-checked', () => {
    expect(refreshSpecs(p)[3]).toEqual({ state: 'open' })
  })
})

describe('applying a relaxation to the settings', () => {
  const base = {
    ...settingsFromProfile(EMPTY_PROFILE, '2026-12-15'),
    maxCookTime: '20',
    restrictions: ['vegan', 'nut-free'],
    avoidText: 'Salt, oil',
  }

  it('clears the cook-time limit', () => {
    expect(applyRelaxation(base, { kind: 'max_cook_time', value: null }).maxCookTime).toBe('')
  })

  it('drops just the named restriction', () => {
    expect(applyRelaxation(base, { kind: 'restriction', value: 'vegan' }).restrictions).toEqual([
      'nut-free',
    ])
  })

  it('drops just the named avoided ingredient, ignoring case', () => {
    expect(applyRelaxation(base, { kind: 'avoid', value: 'salt' }).avoidText).toBe('oil')
  })
})

describe('remembering what plans showed', () => {
  beforeEach(() => localStorage.clear())

  it('records a new plan’s recipes with the day it was made, newest first', () => {
    rememberPlan(plan([planned(0, true), planned(1, true), unfilled(2)]), '2026-12-15')
    rememberPlan(plan([planned(5, true)]), '2026-12-16')
    expect(loadSeenRecipes()).toEqual([
      { recipe_id: 'r5', shown_on: '2026-12-16' },
      { recipe_id: 'r0', shown_on: '2026-12-15' },
      { recipe_id: 'r1', shown_on: '2026-12-15' },
    ])
  })

  it('forgets sightings older than the variety window', () => {
    localStorage.setItem(
      SEEN_STORAGE_KEY,
      JSON.stringify([{ recipe_id: 'old', shown_on: '2026-10-01' }]),
    )
    rememberPlan(plan([planned(0, true)]), '2026-12-15')
    expect(loadSeenRecipes().map((r) => r.recipe_id)).toEqual(['r0'])
  })

  it('treats damaged storage as nothing seen', () => {
    localStorage.setItem(SEEN_STORAGE_KEY, '{not json')
    expect(loadSeenRecipes()).toEqual([])
  })
})
