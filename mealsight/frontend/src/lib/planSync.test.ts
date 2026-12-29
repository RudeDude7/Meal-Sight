import { beforeEach, describe, expect, it, vi } from 'vitest'

import {
  contentOf,
  describeLoss,
  lossSentence,
  readSlot,
  saveGuarded,
  type LocalPlan,
} from '@/lib/planSync'
import { ACTIVE_PLAN_STORAGE_KEY, PLAN_STORAGE_KEY, saveStoredPlan } from '@/lib/planState'
import type { StoredPlan } from '@/lib/planState'
import type { MealPlanDay, MealPlanResult } from '@/types/mealPlan'

const day = (i: number, extra: Record<string, unknown> = {}): MealPlanDay =>
  ({
    state: 'planned',
    day_index: i,
    date: `2026-12-${15 + i}`,
    locked: false,
    recipe_id: `r${i}`,
    recipe_name: `Recipe ${i}`,
    ...extra,
  }) as MealPlanDay

const plan = (days: MealPlanDay[]): MealPlanResult =>
  ({
    days,
    start_date: '2026-12-15',
    shared_ingredients: [],
    purchases_saved: 0,
    already_have: [],
  }) as unknown as MealPlanResult

function stored(extra: Partial<StoredPlan> = {}): Omit<StoredPlan, 'version'> {
  return {
    savedAt: '2026-12-16T10:00:00Z',
    settings: { startDate: '2026-12-15' } as StoredPlan['settings'],
    plan: plan([day(0), day(1), day(2)]),
    locks: [],
    cooked: {},
    checked: [],
    rolledPast: [],
    ...extra,
  }
}

beforeEach(() => {
  localStorage.clear()
  vi.restoreAllMocks()
})

describe('what a stored plan says', () => {
  it('ignores when it was saved and the order its keys came in', () => {
    const a = stored({ savedAt: 'one' })
    const b = { ...stored({ savedAt: 'two' }) }
    const reordered = Object.fromEntries(Object.entries(b).reverse()) as Omit<StoredPlan, 'version'>
    expect(contentOf(a)).toBe(contentOf(reordered))
    expect(contentOf(stored({ locks: [1] }))).not.toBe(contentOf(a))
    expect(contentOf(null)).toBe('')
  })
})

describe('saving only what this tab has seen', () => {
  const setItem = (): ReturnType<typeof vi.spyOn> => vi.spyOn(Storage.prototype, 'setItem')

  it('writes a plan into an empty slot this tab knew to be empty', () => {
    const result = saveGuarded('draft', stored(), readSlot('draft'))
    expect(result.kind).toBe('written')
    expect(readSlot('draft').stored?.plan.days).toHaveLength(3)
  })

  it('does not write what would change nothing, so opening a second tab is not an edit', () => {
    saveStoredPlan(stored(), 'draft')
    const known = readSlot('draft')
    const spy = setItem()

    const result = saveGuarded('draft', stored({ savedAt: 'a later moment' }), known)

    expect(result.kind).toBe('same')
    expect(spy).not.toHaveBeenCalled()
  })

  it('writes a real change, and the next write sees the slot as this tab left it', () => {
    saveStoredPlan(stored(), 'draft')
    const first = saveGuarded('draft', stored({ locks: [1] }), readSlot('draft'))
    if (first.kind !== 'written') throw new Error('expected a write')
    expect(saveGuarded('draft', stored({ locks: [1, 2] }), first.known).kind).toBe('written')
  })

  it('refuses to overwrite what another tab changed since, and leaves it as that tab wrote it', () => {
    saveStoredPlan(stored(), 'draft')
    const known = readSlot('draft')
    saveStoredPlan(
      stored({ locks: [0], cooked: { '0': { meal_id: 9, cooked_at: 'x', rating: null } } }),
      'draft',
    )
    const theirs = localStorage.getItem(PLAN_STORAGE_KEY)

    const result = saveGuarded('draft', stored({ locks: [2] }), known)

    expect(result.kind).toBe('conflict')
    expect(localStorage.getItem(PLAN_STORAGE_KEY)).toBe(theirs)
  })

  it('refuses when the plan was removed, or appeared, since this tab looked', () => {
    saveStoredPlan(stored(), 'draft')
    const had = readSlot('draft')
    localStorage.removeItem(PLAN_STORAGE_KEY)
    expect(saveGuarded('draft', stored({ locks: [1] }), had).kind).toBe('conflict')

    const empty = readSlot('draft')
    saveStoredPlan(stored(), 'draft')
    expect(saveGuarded('draft', stored({ locks: [1] }), empty).kind).toBe('conflict')
  })

  it('sees a change by a writer that keeps no count, as the Grocery page does', () => {
    saveStoredPlan(stored(), 'active')
    const known = readSlot('active')
    saveStoredPlan({ ...stored(), plan: plan([day(0), day(1)]) }, 'active') // the Grocery page's own write

    expect(saveGuarded('active', stored({ locks: [1] }), known).kind).toBe('conflict')
    expect(localStorage.getItem(ACTIVE_PLAN_STORAGE_KEY)).toContain('"day_index":1')
  })

  it('a rewrite that only changes when it was saved is not a conflict', () => {
    saveStoredPlan(stored(), 'draft')
    const known = readSlot('draft')
    saveStoredPlan(stored({ savedAt: 'another tab, just opened' }), 'draft')

    expect(saveGuarded('draft', stored({ locks: [1] }), known).kind).toBe('written')
  })
})

describe('what showing the other tab’s plan would discard', () => {
  const local = (extra: Partial<LocalPlan> = {}): LocalPlan => ({
    plan: plan([day(0), day(1), day(2)]),
    locks: [],
    checked: [],
    cooked: {},
    ...extra,
  })

  it('nothing, and says so, when this tab changed nothing', () => {
    const parts = describeLoss(local(), local())
    expect(parts).toEqual([])
    expect(lossSentence(parts)).toBe(
      'Nothing from this tab would be lost: you have not changed anything here since.',
    )
  })

  it('counts the locks set and taken off here', () => {
    expect(describeLoss(local({ locks: [0] }), local({ locks: [1, 2] }))).toEqual([
      'the 2 locks you set here',
      'the 1 lock you took off here',
    ])
    expect(lossSentence(describeLoss(local(), local({ locks: [1, 2] })))).toBe(
      'Showing the current plan will discard the 2 locks you set here.',
    )
  })

  it('counts ticks, days changed, and days cooked here, and says the meals stay in history', () => {
    const synced = local()
    const here = local({
      checked: ['onion', 'beef'],
      plan: plan([day(0), day(1, { recipe_id: 'swapped' }), day(2, { state: 'done' })]),
      cooked: { '2': { meal_id: 4, cooked_at: 'x', rating: null } },
    })
    const parts = describeLoss(synced, here)
    expect(parts).toContain('2 shopping-list ticks you changed here')
    expect(parts).toContain('1 change to the days of the plan made here')
    expect(parts).toContain(
      'the cooked mark on the 1 day you cooked here (the meals stay in your history)',
    )
    expect(lossSentence(parts)).toMatch(/^Showing the current plan will discard .+, .+ and .+\.$/)
  })

  it('a plan this tab made and never saved is all of the loss', () => {
    expect(describeLoss(null, local())).toEqual(['the plan you made here, which was not saved yet'])
  })
})
