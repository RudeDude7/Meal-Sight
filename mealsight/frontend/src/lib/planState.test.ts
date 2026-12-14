import { beforeEach, describe, expect, it } from 'vitest'

import {
  loadStoredPlan,
  PLAN_STORAGE_KEY,
  planDrift,
  recipesAt,
  refreshSpecs,
  regenerateSpecs,
  removeSpecs,
  sanitizeStoredPlan,
  saveStoredPlan,
  swapSpecs,
} from '@/lib/planState'
import { settingsFromProfile } from '@/lib/planSettings'
import { EMPTY_PROFILE } from '@/lib/browserProfile'
import type { MealPlanDay, MealPlanResult, PlannedDay } from '@/types/mealPlan'

function planned(i: number, id = `r${i}`): PlannedDay {
  return {
    state: 'planned',
    day_index: i,
    date: `2026-12-${15 + i}`,
    locked: false,
    recipe_id: id,
    recipe_name: `Recipe ${id}`,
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
  }
}

function plan(days: MealPlanDay[], extra: Partial<MealPlanResult> = {}): MealPlanResult {
  return {
    days,
    start_date: '2026-12-15',
    today: '2026-12-13',
    timezone: 'UTC',
    pantry_fingerprint: 'aaa',
    pantry_size: 4,
    grocery_list: null,
    total_distinct_ingredients: 3,
    shared_ingredient_count: 0,
    nutrition_summary: {
      total_calories: 0,
      total_protein_g: 0,
      total_carbs_g: 0,
      total_fat_g: 0,
      total_fiber_g: 0,
      total_sodium_mg: 0,
      days_with_nutrition: 0,
      days_total: 0,
      coverage_note: '',
    },
    wall_clock_seconds: 0.2,
    trace_id: 't',
    ...extra,
  }
}

const five = plan([0, 1, 2, 3, 4].map((i) => planned(i)))

describe('day specs', () => {
  it('a swap opens exactly one day and keeps every other recipe', () => {
    const specs = swapSpecs(five, 2)
    expect(specs.map((s) => s.state)).toEqual(['locked', 'locked', 'open', 'locked', 'locked'])
    expect(specs[0]).toMatchObject({ recipe_id: 'r0' })
    expect(specs[3]).toMatchObject({ recipe_id: 'r3' })
  })

  it('removing a day turns it off and keeps the rest', () => {
    expect(removeSpecs(five, 1).map((s) => s.state)).toEqual([
      'locked',
      'off',
      'locked',
      'locked',
      'locked',
    ])
  })

  it('a refresh opens nothing', () => {
    expect(refreshSpecs(five).every((s) => s.state === 'locked')).toBe(true)
  })

  it('regenerate re-chooses every unlocked day and leaves the pinned ones and the off ones', () => {
    const withOff = plan([
      planned(0),
      { state: 'off', day_index: 1, date: '2026-12-16', locked: false },
      planned(2),
      planned(3),
    ])
    expect(regenerateSpecs(withOff, [0]).map((s) => s.state)).toEqual([
      'locked',
      'off',
      'open',
      'open',
    ])
  })

  it('a removed recipe stays kept (and reported) rather than being silently refilled', () => {
    const gone: MealPlanDay = {
      state: 'unavailable',
      day_index: 1,
      date: '2026-12-16',
      locked: true,
      recipe_id: 'old',
      recipe_name: 'Old Stew',
      reason: 'gone',
    }
    const specs = refreshSpecs(plan([planned(0), gone]))
    expect(specs[1]).toEqual({ state: 'locked', recipe_id: 'old', recipe_name: 'Old Stew' })
  })

  it('recipesAt names what is being replaced', () => {
    expect(recipesAt(five, [1, 3])).toEqual(['r1', 'r3'])
  })
})

describe('storage', () => {
  beforeEach(() => localStorage.clear())
  const settings = settingsFromProfile(EMPTY_PROFILE, '2026-12-15')

  it('a saved plan comes back with its locks and settings', () => {
    saveStoredPlan({ savedAt: 'now', settings, plan: five, locks: [0, 3] })
    const back = loadStoredPlan()
    expect(back?.locks).toEqual([0, 3])
    expect(back?.plan.days).toHaveLength(5)
    expect(back?.settings.startDate).toBe('2026-12-15')
  })

  it('nothing stored is null, and garbage is dropped, never half-used', () => {
    expect(loadStoredPlan()).toBeNull()
    localStorage.setItem(PLAN_STORAGE_KEY, '{not json')
    expect(loadStoredPlan()).toBeNull()
    localStorage.setItem(
      PLAN_STORAGE_KEY,
      JSON.stringify({ version: 1, plan: { days: [{ state: 'bogus' }] } }),
    )
    expect(loadStoredPlan()).toBeNull()
  })

  it('a plan from another version is ignored', () => {
    expect(sanitizeStoredPlan({ version: 2, plan: five, settings, locks: [] })).toBeNull()
  })

  it('a day with a bad date is rejected', () => {
    const bad = plan([{ ...planned(0), date: 'tomorrow' }])
    expect(sanitizeStoredPlan({ version: 1, plan: bad, settings, locks: [] })).toBeNull()
  })
})

describe('planDrift', () => {
  it('sees a changed pantry and the difference in what has to be bought', () => {
    const fresh = plan(five.days, { pantry_fingerprint: 'bbb', total_distinct_ingredients: 6 })
    expect(planDrift(five, fresh)).toMatchObject({ pantryChanged: true, buyBefore: 3, buyNow: 6 })
  })

  it('reports a recipe that has since disappeared, once', () => {
    const gone: MealPlanDay = {
      state: 'unavailable',
      day_index: 0,
      date: '2026-12-15',
      locked: true,
      recipe_id: 'r0',
      recipe_name: 'Recipe r0',
      reason: 'gone',
    }
    const fresh = plan([gone, ...five.days.slice(1)])
    expect(planDrift(five, fresh).removedRecipes).toEqual(['Recipe r0'])
    expect(planDrift(fresh, fresh).removedRecipes).toEqual([])
  })

  it('is quiet when nothing changed', () => {
    expect(planDrift(five, five)).toMatchObject({ pantryChanged: false, removedRecipes: [] })
  })
})
