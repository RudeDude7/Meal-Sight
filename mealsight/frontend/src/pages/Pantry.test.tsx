import { act } from 'react'
import { createRoot } from 'react-dom/client'
import type { Root } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { Pantry } from '@/pages/Pantry'
import { ACTIVE_PLAN_STORAGE_KEY } from '@/lib/planState'
import type { MealPlanResult, PlannedDay } from '@/types/mealPlan'
import type { PantryItem } from '@/types/pantry'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const getPantry = vi.fn()
const deletePantryItem = vi.fn()
const deletePantryItems = vi.fn()
const logWaste = vi.fn()
const createMealPlan = vi.fn()
const getExpiring = vi.fn()
const getRecipeByIngredients = vi.fn()
vi.mock('@/api/pantry', () => ({
  getPantry: (...a: unknown[]) => getPantry(...a),
  getExpiringPantryItems: () => getExpiring(),
  deletePantryItem: (...a: unknown[]) => deletePantryItem(...a),
  deletePantryItems: (...a: unknown[]) => deletePantryItems(...a),
  editPantryItem: vi.fn(),
  addPantryItem: vi.fn(),
  listAliases: () => Promise.resolve({ aliases: [] }),
  forgetAlias: vi.fn(),
  confirmGroceries: vi.fn(),
  scanGroceries: vi.fn(),
}))
vi.mock('@/api/waste', () => ({ logWaste: (...a: unknown[]) => logWaste(...a) }))
vi.mock('@/api/mealPlan', () => ({ createMealPlan: (...a: unknown[]) => createMealPlan(...a) }))
vi.mock('@/api/recipes', () => ({
  getRecipeByIngredients: (...a: unknown[]) => getRecipeByIngredients(...a),
}))

const row = (id: number, name: string, extra: Partial<PantryItem> = {}): PantryItem => ({
  id,
  name,
  quantity: 4,
  unit: null,
  category: 'protein',
  freshness_status: 'fresh',
  estimated_shelf_days: 14,
  days_remaining: 5,
  added_date: '2026-12-20',
  last_seen_date: '2026-12-20',
  source: 'manual',
  expiry_date: '2026-12-28',
  expiry_source: 'estimated',
  manufactured_date: null,
  duration_value: null,
  duration_unit: null,
  ...extra,
})
const EXPIRED = { days_remaining: -3, expiry_date: '2026-12-20' }
const PANTRY = [row(1, 'egg'), row(2, 'kiwi'), row(3, 'milk', EXPIRED), row(4, 'cream', EXPIRED)]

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
const NO_EGG = (i: number): PlannedDay =>
  day(i, { can_cook: false, missing_ingredient_names: ['egg'] })
const FOUR = [day(0), day(1), day(2), day(3)]

/** The plan held in this browser: four days; once the egg is gone, days 1 and 3 (Fri 25, Sun 27) cannot be cooked. */
function holdAPlan(): void {
  localStorage.setItem(
    ACTIVE_PLAN_STORAGE_KEY,
    JSON.stringify({
      version: 1,
      savedAt: '',
      settings: {
        days: '4',
        servings: '2',
        startDate: '2026-12-24',
        restrictions: [],
        avoidText: '',
        dislikes: [],
        maxCookTime: '',
      },
      plan: plan(FOUR),
      locks: [],
      cooked: {},
      checked: [],
      confirmed: { planId: 'p1', confirmedAt: '2026-12-23T10:00:00Z' },
    }),
  )
}
/** The plan evaluated twice: as it is, then as it reads once the egg has gone. */
function eggIsUsedByTwoDays(): void {
  createMealPlan.mockResolvedValueOnce(plan(FOUR))
  createMealPlan.mockResolvedValueOnce(plan([day(0), NO_EGG(1), day(2), NO_EGG(3)]))
}
function nothingIsUsed(): void {
  createMealPlan.mockResolvedValue(plan(FOUR))
}

let root: Root | undefined
let host: HTMLElement | undefined
async function mount(): Promise<HTMLElement> {
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  await act(async () => {
    root?.render(
      <MemoryRouter>
        <Pantry />
      </MemoryRouter>,
    )
  })
  return host
}
const button = (label: string, within: ParentNode = document): HTMLButtonElement | undefined =>
  [...within.querySelectorAll('button')].find((b) => b.textContent?.trim() === label)
/** An expired item's own "Throw out" button: found from its name, as those rows have no checkbox. */
function throwOutButtonFor(page: HTMLElement, name: string): HTMLButtonElement | undefined {
  return [...page.querySelectorAll('button')].find((b) => {
    if (b.textContent?.trim() !== 'Throw out') return false
    let el: HTMLElement | null = b.parentElement
    while (el && el !== page && !el.textContent?.includes(name)) el = el.parentElement
    return el !== null && el !== page && (el.textContent?.match(/Throw out/g) ?? []).length === 1
  })
}

/** The row for one item: the nearest element around its own checkbox that holds its buttons. */
function rowFor(page: HTMLElement, name: string): HTMLElement {
  let el = page.querySelector(`input[aria-label="Select ${name}"]`)?.parentElement ?? null
  while (el && !button('Edit', el)) el = el.parentElement
  if (!el) throw new Error(`no row for ${name}`)
  return el
}
async function click(el: HTMLElement | undefined): Promise<void> {
  if (!el) throw new Error('button not found')
  await act(async () => {
    el.click()
  })
}
const planNote = (page: HTMLElement): string | null =>
  page.querySelector('[data-testid="plan-impact"]')?.textContent ?? null

beforeEach(() => {
  localStorage.clear()
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(new Date('2026-12-23T12:00:00Z'))
  for (const fn of [
    getPantry,
    deletePantryItem,
    deletePantryItems,
    logWaste,
    createMealPlan,
    getExpiring,
    getRecipeByIngredients,
  ])
    fn.mockReset()
  getExpiring.mockResolvedValue({ items: [], count: 0 })
  getPantry.mockResolvedValue({ items: PANTRY, count: PANTRY.length })
  deletePantryItem.mockResolvedValue(undefined)
  deletePantryItems.mockResolvedValue({
    outcomes: [{ id: 1, status: 'deleted', name: 'egg' }],
    deleted_count: 1,
    not_found_count: 0,
    failed_count: 0,
  })
  logWaste.mockResolvedValue({ insight: null, removal: { deleted: true } })
})
afterEach(() => {
  if (root) act(() => root?.unmount())
  host?.remove()
  root = undefined
  host = undefined
  vi.useRealTimers()
})

describe('removing something the plan uses', () => {
  it('names the days that use it, as a note and not a question', async () => {
    holdAPlan()
    eggIsUsedByTwoDays()
    const page = await mount()

    await click(button('Remove', rowFor(page, 'egg')))
    await click(button('Yes, remove', rowFor(page, 'egg')))

    expect(deletePantryItem).toHaveBeenCalledWith(1) // it was never held back
    expect(planNote(page)).toContain('Fri Dec 25 and Sun Dec 27 of your plan use egg.')
    expect(page.querySelector('[role="alertdialog"]')).toBeNull() // and nothing asks
  })

  it('says nothing for an item no plan day uses', async () => {
    holdAPlan()
    nothingIsUsed()
    const page = await mount()

    await click(button('Remove', rowFor(page, 'kiwi')))
    await click(button('Yes, remove', rowFor(page, 'kiwi')))

    expect(deletePantryItem).toHaveBeenCalledWith(2)
    expect(planNote(page)).toBeNull()
  })

  it('says nothing, and does not ask the server about a plan, when there is no plan', async () => {
    const page = await mount()

    await click(button('Remove', rowFor(page, 'egg')))
    await click(button('Yes, remove', rowFor(page, 'egg')))

    expect(deletePantryItem).toHaveBeenCalledWith(1)
    expect(planNote(page)).toBeNull()
    expect(createMealPlan).not.toHaveBeenCalled()
  })

  it('does the same for a bulk delete', async () => {
    holdAPlan()
    eggIsUsedByTwoDays()
    const page = await mount()

    await click(page.querySelector('input[aria-label="Select egg"]') as HTMLElement)
    await click(button('Remove 1 selected'))
    await click(button('Yes, remove 1 item'))

    expect(deletePantryItems).toHaveBeenCalledWith([1])
    expect(planNote(page)).toContain('Fri Dec 25 and Sun Dec 27 of your plan use egg.')
  })

  it('does the same for Throw out', async () => {
    holdAPlan()
    createMealPlan.mockResolvedValueOnce(plan(FOUR))
    createMealPlan.mockResolvedValueOnce(plan([day(0), NO_EGG(1), day(2), day(3)]))
    const page = await mount()

    await click(throwOutButtonFor(page, 'milk'))

    expect(logWaste).toHaveBeenCalled()
    expect(planNote(page)).toContain('Fri Dec 25 of your plan uses milk.')
  })

  it('does the same for Throw out all', async () => {
    holdAPlan()
    eggIsUsedByTwoDays()
    const page = await mount()

    await click(button('Throw out all 2'))
    await click(button('Yes, throw out 2'))

    expect(logWaste).toHaveBeenCalledTimes(2)
    expect(planNote(page)).toContain('of your plan use what you threw out.')
  })
})

describe('recipes that use an expiring item', () => {
  const expiringItem = (name: string, days: number) => ({
    name,
    quantity: 4,
    unit: null,
    days_remaining: days,
    suggested_action: `Use ${name} soon.`,
  })
  const toggles = (page: HTMLElement) => [
    ...page.querySelectorAll<HTMLButtonElement>('[data-testid="recipes-using-toggle"]'),
  ]

  it('offers the disclosure on expiring-soon rows only, and asks for nothing on load', async () => {
    getExpiring.mockResolvedValue({
      items: [expiringItem('egg', 2), expiringItem('milk', -3), expiringItem('cream', -3)],
      count: 3,
    })
    const page = await mount()

    expect(toggles(page)).toHaveLength(1) // egg: kiwi is not expiring, milk and cream are expired
    expect(toggles(page)[0]?.getAttribute('aria-label')).toBe('Show recipes that use egg')
    expect(getRecipeByIngredients).not.toHaveBeenCalled()
  })

  it('looks the recipes up only when one is opened, and each links to its page', async () => {
    getExpiring.mockResolvedValue({ items: [expiringItem('egg', 2)], count: 1 })
    getRecipeByIngredients.mockResolvedValue({
      results: [
        {
          id: '52855',
          name: 'Banana Pancakes',
          cuisine: null,
          meal_type: null,
          cook_time_minutes: 20,
          match_percentage: 1,
          matched_ingredient_names: ['Egg'],
          recipe_ingredient_count: 6,
        },
      ],
      total_matched: 1,
    })
    const page = await mount()

    await click(toggles(page)[0])

    expect(getRecipeByIngredients).toHaveBeenCalledTimes(1)
    expect(getRecipeByIngredients.mock.calls[0]?.[0]).toEqual(['egg'])
    expect(page.querySelector('[data-testid="recipes-using-list"] a')?.getAttribute('href')).toBe(
      '/recipe/52855',
    )
  })
})
