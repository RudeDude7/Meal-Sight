import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { describePlanImpact, probePlans } from '@/lib/planImpact'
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

describe('which plan days use what was removed', () => {
  it('says nothing, and asks the server nothing, when there is no plan', async () => {
    expect(await probePlans()).toBeNull()
    expect(await describePlanImpact(null, 'egg')).toEqual([])
    expect(createMealPlan).not.toHaveBeenCalled()
  })

  it('ignores a plan that is over', async () => {
    keep(ACTIVE_PLAN_STORAGE_KEY, [day(0), day(1)])
    vi.setSystemTime(new Date('2027-01-30T12:00:00Z'))

    expect(await probePlans()).toBeNull()
    expect(createMealPlan).not.toHaveBeenCalled()
  })

  it('names exactly the days that read differently once it is gone', async () => {
    keep(ACTIVE_PLAN_STORAGE_KEY, [day(0), day(1), day(2), day(3)])
    createMealPlan.mockResolvedValueOnce(plan([day(0), day(1), day(2), day(3)]))
    createMealPlan.mockResolvedValueOnce(plan([day(0), WITHOUT_EGGS(1), day(2), WITHOUT_EGGS(3)]))

    const probe = await probePlans()
    const notes = await describePlanImpact(probe, 'egg')

    expect(notes).toEqual(['Fri Dec 25 and Sun Dec 27 of your plan use egg.'])
  })

  it('says nothing when no day reads differently', async () => {
    keep(ACTIVE_PLAN_STORAGE_KEY, [day(0), day(1)])
    createMealPlan.mockResolvedValue(plan([day(0), day(1)]))

    const notes = await describePlanImpact(await probePlans(), 'kiwi')

    expect(notes).toEqual([])
  })

  it('does not blame this removal for a change that was already there before it', async () => {
    // Day 1 had already drifted (an earlier, unacted-on pantry change); only day 2 changes with this removal.
    keep(ACTIVE_PLAN_STORAGE_KEY, [day(0), day(1), day(2)])
    createMealPlan.mockResolvedValueOnce(plan([day(0), WITHOUT_EGGS(1), day(2)]))
    createMealPlan.mockResolvedValueOnce(plan([day(0), WITHOUT_EGGS(1), WITHOUT_EGGS(2)]))

    const notes = await describePlanImpact(await probePlans(), 'milk')

    expect(notes).toEqual(['Sat Dec 26 of your plan uses milk.'])
  })

  it('names a draft as a draft, and each plan on its own line', async () => {
    keep(ACTIVE_PLAN_STORAGE_KEY, [day(0), day(1)])
    keep(PLAN_STORAGE_KEY, [day(0), day(1)])
    createMealPlan.mockImplementation(async () => plan([day(0), day(1)]))
    const probe = await probePlans()
    createMealPlan.mockImplementation(async () => plan([WITHOUT_EGGS(0), day(1)]))

    const notes = await describePlanImpact(probe, 'egg')

    expect(notes).toEqual([
      'Thu Dec 24 of your plan uses egg.',
      'Thu Dec 24 of your draft plan uses egg.',
    ])
  })

  it('never gets in the way: a failed check is no note and no error', async () => {
    keep(ACTIVE_PLAN_STORAGE_KEY, [day(0)])
    createMealPlan.mockRejectedValue(new Error('offline'))

    expect(await probePlans()).toBeNull()
    expect(await describePlanImpact(null, 'egg')).toEqual([])
  })
})
