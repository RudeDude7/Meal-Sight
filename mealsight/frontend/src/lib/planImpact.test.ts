import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { planImpactOf } from '@/lib/planImpact'
import { ACTIVE_PLAN_STORAGE_KEY, PLAN_STORAGE_KEY } from '@/lib/planState'
import type { MealPlanResult, PlannedDay } from '@/types/mealPlan'

const createMealPlan = vi.fn()
vi.mock('@/api/mealPlan', () => ({ createMealPlan: (...a: unknown[]) => createMealPlan(...a) }))

const day = (i: number, extra: Partial<PlannedDay> = {}): PlannedDay => ({
  state: 'planned',
  day_index: i,
  date: `2026-12-${String(24 + i).padStart(2, '0')}`,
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
})
const plan = (days: PlannedDay[]): MealPlanResult =>
  ({
    days,
    start_date: '2026-12-24',
    grocery_list: null,
    total_distinct_ingredients: 0,
  }) as MealPlanResult
const WITHOUT_EGGS = (i: number): PlannedDay =>
  day(i, { can_cook: false, missing_ingredient_names: ['egg'] })

const keep = (key: string, days: PlannedDay[]): void =>
  localStorage.setItem(
    key,
    JSON.stringify({
      version: 1,
      savedAt: '',
      settings: {
        days: String(days.length),
        servings: '2',
        startDate: '2026-12-24',
        restrictions: [],
        avoidText: '',
        dislikes: [],
        maxCookTime: '',
      },
      plan: plan(days),
      locks: [],
      cooked: {},
      checked: [],
      ...(key === ACTIVE_PLAN_STORAGE_KEY
        ? { confirmed: { planId: 'p1', confirmedAt: '2026-12-23T10:00:00Z' } }
        : {}),
    }),
  )

beforeEach(() => {
  localStorage.clear()
  createMealPlan.mockReset()
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(new Date('2026-12-23T12:00:00Z'))
})
afterEach(() => vi.useRealTimers())

/** Evaluates as it is, or (when the request carries the what-if) as `afterwards` reads. */
const evaluates = (now: MealPlanResult, afterwards: MealPlanResult): void => {
  createMealPlan.mockImplementation(async (request: { without_pantry_item_ids?: number[] }) =>
    request.without_pantry_item_ids ? afterwards : now,
  )
}

describe('which plan days use what is about to be removed', () => {
  it('says nothing, and asks the server nothing, when there is no plan', async () => {
    expect(await planImpactOf([1], 'egg')).toEqual([])
    expect(createMealPlan).not.toHaveBeenCalled()
  })

  it('asks nothing for nothing', async () => {
    keep(ACTIVE_PLAN_STORAGE_KEY, [day(0)])
    expect(await planImpactOf([], 'egg')).toEqual([])
    expect(createMealPlan).not.toHaveBeenCalled()
  })

  it('ignores a plan that is over', async () => {
    keep(ACTIVE_PLAN_STORAGE_KEY, [day(0), day(1)])
    vi.setSystemTime(new Date('2027-01-30T12:00:00Z'))

    expect(await planImpactOf([1], 'egg')).toEqual([])
    expect(createMealPlan).not.toHaveBeenCalled()
  })

  it('asks about the plan as it is dated, whatever the form was last left at', async () => {
    keep(ACTIVE_PLAN_STORAGE_KEY, [day(0), day(1)])
    const stored = JSON.parse(localStorage.getItem(ACTIVE_PLAN_STORAGE_KEY) as string)
    stored.settings.startDate = '2027-06-01' // the form moved on; the plan did not
    localStorage.setItem(ACTIVE_PLAN_STORAGE_KEY, JSON.stringify(stored))
    evaluates(plan([day(0), day(1)]), plan([day(0), day(1)]))

    await planImpactOf([7], 'egg')

    expect(
      createMealPlan.mock.calls.map((c) => (c[0] as { start_date: string }).start_date),
    ).toEqual(['2026-12-24', '2026-12-24'])
  })

  it('names exactly the days that read differently without it, asking as a what-if', async () => {
    keep(ACTIVE_PLAN_STORAGE_KEY, [day(0), day(1), day(2), day(3)])
    evaluates(
      plan([day(0), day(1), day(2), day(3)]),
      plan([day(0), WITHOUT_EGGS(1), day(2), WITHOUT_EGGS(3)]),
    )

    const notes = await planImpactOf([7], 'egg')

    expect(notes).toEqual(['Fri Dec 25 and Sun Dec 27 of your plan use egg.'])
    const asked = createMealPlan.mock.calls.map(
      (c) => c[0] as { without_pantry_item_ids?: number[] },
    )
    expect(asked.some((r) => r.without_pantry_item_ids?.[0] === 7)).toBe(true)
  })

  it('says nothing when no day reads differently', async () => {
    keep(ACTIVE_PLAN_STORAGE_KEY, [day(0), day(1)])
    createMealPlan.mockResolvedValue(plan([day(0), day(1)]))

    expect(await planImpactOf([3], 'kiwi')).toEqual([])
  })

  it('does not blame this removal for a change that was already there before it', async () => {
    // Day 1 had already drifted (an earlier, unacted-on pantry change); only day 2 changes with this removal.
    keep(ACTIVE_PLAN_STORAGE_KEY, [day(0), day(1), day(2)])
    evaluates(
      plan([day(0), WITHOUT_EGGS(1), day(2)]),
      plan([day(0), WITHOUT_EGGS(1), WITHOUT_EGGS(2)]),
    )

    expect(await planImpactOf([4], 'milk')).toEqual(['Sat Dec 26 of your plan uses milk.'])
  })

  it('names a draft as a draft, and each plan on its own line', async () => {
    keep(ACTIVE_PLAN_STORAGE_KEY, [day(0), day(1)])
    keep(PLAN_STORAGE_KEY, [day(0), day(1)])
    evaluates(plan([day(0), day(1)]), plan([WITHOUT_EGGS(0), day(1)]))

    expect(await planImpactOf([1], 'egg')).toEqual([
      'Thu Dec 24 of your plan uses egg.',
      'Thu Dec 24 of your draft plan uses egg.',
    ])
  })

  it('counts a locked day like any other: a lock decides re-planning, not whether the sums run', async () => {
    keep(ACTIVE_PLAN_STORAGE_KEY, [day(0, { locked: true }), day(1)])
    evaluates(
      plan([day(0, { locked: true }), day(1)]),
      plan([{ ...WITHOUT_EGGS(0), locked: true }, day(1)]),
    )

    expect(await planImpactOf([1], 'egg')).toEqual(['Thu Dec 24 of your plan uses egg.'])
  })

  it('never gets in the way: a failed check is no note and no error', async () => {
    keep(ACTIVE_PLAN_STORAGE_KEY, [day(0)])
    createMealPlan.mockRejectedValue(new Error('offline'))

    expect(await planImpactOf([1], 'egg')).toEqual([])
  })
})
