import { beforeEach, describe, expect, it } from 'vitest'

import {
  affectedDays,
  loadStoredPlan,
  markCooked,
  PLAN_STORAGE_KEY,
  planDrift,
  recipesAt,
  refreshSpecs,
  regenerateSpecs,
  removeSpecs,
  sanitizeStoredPlan,
  saveStoredPlan,
  swapSpecs,
  planReadiness,
} from '@/lib/planState'
import { describeReconcile } from '@/lib/planState'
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
    shared_ingredients: [],
    purchases_saved: 0,
    already_have: [],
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
    saveStoredPlan({ savedAt: 'now', settings, plan: five, locks: [0, 3], cooked: {}, checked: [] })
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
  it('sees a pantry change that alters what a day can do, and the difference in what has to be bought', () => {
    const days = five.days.map((d) =>
      d.day_index === 2 && d.state === 'planned'
        ? { ...d, can_cook: false, missing_ingredient_names: ['saffron'] }
        : d,
    )
    const fresh = plan(days, { total_distinct_ingredients: 6 })
    expect(planDrift(five, fresh)).toMatchObject({ pantryChanged: true, buyBefore: 3, buyNow: 6 })
  })

  it('sees a change in QUANTITY alone: four eggs to one makes a day run out, the same names throughout', () => {
    const days = five.days.map((d) =>
      d.day_index === 3 && d.state === 'planned'
        ? {
            ...d,
            can_cook: false,
            runs_out: [{ name: 'Eggs', need: 2, left: 0, short_by: 2, unit: null, used_by: [1] }],
          }
        : d,
    )
    const fresh = plan(days)

    expect(fresh.pantry_fingerprint).toBe(five.pantry_fingerprint) // the old, names-only signal saw nothing
    expect(planDrift(five, fresh).pantryChanged).toBe(true)
  })

  it('does not fire for a pantry change the plan shows nothing of', () => {
    // A different pantry (another hash, another size, more rows) that every day, the list and the sentences read
    // exactly as before: the notice stays quiet.
    const fresh = plan(five.days, { pantry_fingerprint: 'zzz', pantry_size: 40 })
    expect(planDrift(five, fresh).pantryChanged).toBe(false)
  })

  it('does not fire for a quantity change that crosses nothing: three eggs instead of four, still enough', () => {
    const noted = five.days.map((d) =>
      d.state === 'planned'
        ? {
            ...d,
            sufficiency: {
              servings: 2,
              checked_count: 1,
              not_checked_count: 4,
              short: [],
              not_checked: [],
            },
          }
        : d,
    )
    expect(planDrift(plan(noted), plan(noted)).pantryChanged).toBe(false)
  })

  it('notices a plan saved the old way: its stored list is worded differently from the one now written', () => {
    const line = (amount: string | undefined, text: string) => ({
      name: 'carrot',
      quantities: [{ quantity: amount === undefined ? 0.25 : 1, unit: null }],
      quantity_text: text,
      amount_text: amount,
      needed_for: [],
      importance: 'important' as const,
      section: 'produce' as const,
      is_staple: false,
      verify_note: null,
      checked: false,
    })
    const list = (items: ReturnType<typeof line>[]) => ({
      id: 0,
      status: 'plan',
      created_at: '',
      sections: [{ section: 'produce' as const, items }],
    })
    const old = plan(five.days, { grocery_list: list([line(undefined, '0.25 carrot')]) })
    const now = plan(five.days, { grocery_list: list([line('1', '1 carrot')]) })

    expect(planDrift(old, now).pantryChanged).toBe(true)
    expect(planDrift(now, now).pantryChanged).toBe(false)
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

describe('cooking a planned day', () => {
  it('markCooked turns that one day into a cooked day and leaves the rest', () => {
    const marked = markCooked(five, 1)
    expect(marked.days.map((d) => d.state)).toEqual([
      'planned',
      'done',
      'planned',
      'planned',
      'planned',
    ])
    expect(marked.days[1]).toMatchObject({ recipe_id: 'r1', locked: true, date: '2026-12-16' })
  })

  it('a cooked day is kept as done, never re-chosen, whatever else changes', () => {
    const specs = swapSpecs(markCooked(five, 1), 3)
    expect(specs.map((s) => s.state)).toEqual(['locked', 'done', 'locked', 'open', 'locked'])
    expect(specs[1]).toMatchObject({ recipe_id: 'r1' })
    expect(regenerateSpecs(markCooked(five, 1), []).map((s) => s.state)).toEqual([
      'open',
      'done',
      'open',
      'open',
      'open',
    ])
  })

  it('a day cooked while missing items keeps those names, and hands them back to the planner every time', () => {
    const missing: MealPlanResult = {
      ...five,
      days: five.days.map((d) =>
        d.state === 'planned' && d.day_index === 1
          ? { ...d, missing_ingredient_names: ['saffron', 'cardamom'] }
          : d,
      ),
    }

    const marked = markCooked(missing, 1)

    expect(marked.days[1]).toMatchObject({ state: 'done', still_needed: ['saffron', 'cardamom'] })
    expect(swapSpecs(marked, 3)[1]).toMatchObject({
      state: 'done',
      still_needed: ['saffron', 'cardamom'],
    })
    expect(regenerateSpecs(marked, [])[1]).toMatchObject({ still_needed: ['saffron', 'cardamom'] })
  })

  it('a day cooked missing nothing carries no still_needed at all', () => {
    const marked = markCooked(five, 1)

    expect(marked.days[1]).not.toHaveProperty('still_needed')
    expect(swapSpecs(marked, 3)[1]).not.toHaveProperty('still_needed')
  })
})

describe('affectedDays', () => {
  const before = plan([0, 1, 2, 3, 4].map((i) => planned(i)))
  const withMissing = (changes: Record<number, Partial<PlannedDay>>): MealPlanResult =>
    plan(
      before.days.map((d) =>
        d.state === 'planned' && changes[d.day_index] ? { ...d, ...changes[d.day_index] } : d,
      ),
    )

  it('finds the later days that now have to buy something', () => {
    const after = withMissing({
      2: { missing_ingredient_names: ['egg'] },
      3: { missing_ingredient_names: ['egg', 'milk'] },
    })
    const found = affectedDays(before, after, 0, [])
    expect(found.map((d) => [d.index, d.newlyMissing])).toEqual([
      [2, ['egg']],
      [3, ['egg', 'milk']],
    ])
  })

  it('does not look at the cooked day or anything before it', () => {
    const after = withMissing({
      0: { missing_ingredient_names: ['x'] },
      1: { missing_ingredient_names: ['x'] },
    })
    expect(affectedDays(before, after, 1, [])).toEqual([])
  })

  it('does not count what the day was already missing', () => {
    const was = plan(
      before.days.map((d) =>
        d.day_index === 2 && d.state === 'planned'
          ? { ...d, missing_ingredient_names: ['egg'] }
          : d,
      ),
    )
    expect(affectedDays(was, was, 0, [])).toEqual([])
  })

  it('sees a day that could be cooked and no longer can be, even with nothing new to buy', () => {
    const after = withMissing({ 4: { can_cook: false } })
    expect(affectedDays(before, after, 0, [])).toMatchObject([
      { index: 4, nowUncookable: true, newlyMissing: [] },
    ])
  })

  it('marks a locked day that broke, so a re-plan can leave it alone', () => {
    const after = withMissing({
      2: { missing_ingredient_names: ['egg'] },
      3: { missing_ingredient_names: ['egg'] },
    })
    expect(affectedDays(before, after, 0, [3]).map((d) => [d.index, d.locked])).toEqual([
      [2, false],
      [3, true],
    ])
  })
})

describe('storage of cooked days and ticks', () => {
  beforeEach(() => localStorage.clear())
  const settings = settingsFromProfile(EMPTY_PROFILE, '2026-12-15')

  it('keeps which meal a cooked day became, and what was ticked off', () => {
    saveStoredPlan({
      savedAt: 'now',
      settings,
      plan: markCooked(five, 1),
      locks: [],
      cooked: { '1': { meal_id: 42, cooked_at: '2026-12-16T12:00:00Z', rating: 4 } },
      checked: ['egg'],
    })
    const back = loadStoredPlan()
    expect(back?.cooked['1']).toEqual({ meal_id: 42, cooked_at: '2026-12-16T12:00:00Z', rating: 4 })
    expect(back?.checked).toEqual(['egg'])
    expect(back?.plan.days[1]?.state).toBe('done')
  })

  it('a plan saved before cooking existed loads with none, and without crashing on the new fields', () => {
    const old = {
      version: 1,
      settings,
      locks: [],
      plan: { ...five, shared_ingredients: undefined, already_have: undefined },
    }
    localStorage.setItem(PLAN_STORAGE_KEY, JSON.stringify(old))
    const back = loadStoredPlan()
    expect(back?.cooked).toEqual({})
    expect(back?.checked).toEqual([])
    expect(back?.plan.shared_ingredients).toEqual([])
    expect(back?.plan.already_have).toEqual([])
  })

  it('drops a malformed cooked record rather than half-using it', () => {
    const bad = {
      version: 1,
      settings,
      locks: [],
      plan: five,
      cooked: { '1': { meal_id: 'x' }, '2': { meal_id: 7, cooked_at: 't' } },
    }
    localStorage.setItem(PLAN_STORAGE_KEY, JSON.stringify(bad))
    expect(Object.keys(loadStoredPlan()?.cooked ?? {})).toEqual(['2'])
  })
})

describe('planReadiness', () => {
  const day = (i: number, state: string, canCook = true): Record<string, unknown> => ({
    state,
    day_index: i,
    date: `2026-12-${15 + i}`,
    locked: false,
    can_cook: canCook,
    recipe_id: `r${i}`,
    recipe_name: `Recipe ${i}`,
  })
  const planOf = (days: Record<string, unknown>[], readiness?: unknown): MealPlanResult =>
    ({ days, readiness }) as unknown as MealPlanResult

  it('is read off the days: planned days, the ones the pantry can cook, and the ones that need shopping', () => {
    const plan = planOf([
      day(0, 'planned'),
      day(1, 'planned', false),
      day(2, 'off'),
      day(3, 'done'),
      day(4, 'planned'),
    ])
    expect(planReadiness(plan)).toEqual({
      planned_days: 3,
      cookable_days: 2,
      needs_shopping_days: [1],
    })
  })

  it('follows a change to the days even when the stored block still describes the old plan', () => {
    const old = { planned_days: 5, cookable_days: 5, needs_shopping_days: [] }
    const grown = planOf([day(0, 'planned'), day(1, 'planned', false)], old)
    expect(planReadiness(grown)).toMatchObject({
      planned_days: 2,
      cookable_days: 1,
      needs_shopping_days: [1],
    })
  })

  it('passes on the server’s "fewest things to buy" only while it describes the days that need shopping now', () => {
    const unlock = { steps: [], recipes: 1, cookable_before: 0, cookable_after: 1, complete: true }
    const same = planOf([day(0, 'planned'), day(1, 'planned', false)], {
      planned_days: 2,
      cookable_days: 1,
      needs_shopping_days: [1],
      unlock,
    })
    expect(planReadiness(same).unlock).toEqual(unlock)
    const differs = planOf([day(0, 'planned', false), day(1, 'planned')], {
      planned_days: 2,
      cookable_days: 1,
      needs_shopping_days: [1],
      unlock,
    })
    expect(planReadiness(differs).unlock).toBeUndefined()
  })
})

describe('describeReconcile', () => {
  const none = { removed: [], kept_bought: [], in_pantry: [], added: [] }

  it('names the count and the items removed, and says they were unbought and unneeded', () => {
    expect(describeReconcile({ ...none, removed: ['fig', 'kiwi'] })).toBe(
      'Grocery list updated: 2 items nobody had bought and the plan no longer needs were removed (fig, kiwi).',
    )
  })

  it('says a bought item is kept and marked, and what is already in the pantry stays there', () => {
    const text = describeReconcile({ ...none, kept_bought: ['pear'], in_pantry: ['plum'] })

    expect(text).toContain(
      '1 item you had ticked as bought is kept and marked as no longer in the plan (pear)',
    )
    expect(text).toContain('1 item already in your pantry stays there (plum)')
  })

  it('names what is newly needed', () => {
    expect(describeReconcile({ ...none, added: ['kiwi'] })).toContain(
      '1 item newly needed was added and marked new (kiwi)',
    )
  })

  it('says a line bought in part is back with what is still needed, not that it is new', () => {
    const text = describeReconcile({ ...none, remainder: ['flour'] })

    expect(text).toContain(
      '1 item you had bought only part of is back with what is still needed (flour)',
    )
    expect(text).not.toContain('newly needed')
    expect(text).not.toContain('marked new')
  })

  it('keeps a remainder apart from a genuinely new line when both come back together', () => {
    const text = describeReconcile({ ...none, remainder: ['flour'], added: ['saffron'] })

    expect(text).toContain('only part of is back with what is still needed (flour)')
    expect(text).toContain('1 item newly needed was added and marked new (saffron)')
  })

  it('says a bought line the plan now needs more of is marked to check', () => {
    expect(describeReconcile({ ...none, increased: ['flour'] })).toContain(
      '1 item you had ticked as bought is now needed in a larger quantity, so it is marked to check (flour)',
    )
  })

  it('says so when nothing needed to change', () => {
    expect(describeReconcile(none)).toBe('Grocery list updated. Nothing on it needed to change.')
  })
})
