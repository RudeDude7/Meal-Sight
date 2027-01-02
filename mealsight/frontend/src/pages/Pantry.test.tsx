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
  getCookableRecipes: () => Promise.resolve({ results: [], total_matched: 0 }),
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
/** The plan as it is, and as it reads once `afterwards` is asked (the what-if the confirm shows). */
function planReads(now: MealPlanResult, afterwards: MealPlanResult): void {
  createMealPlan.mockImplementation(async (request: { without_pantry_item_ids?: number[] }) =>
    request.without_pantry_item_ids ? afterwards : now,
  )
}
/** Once the egg has gone, days 1 and 3 (Fri 25, Sun 27) cannot be cooked. */
function eggIsUsedByTwoDays(): void {
  planReads(plan(FOUR), plan([day(0), NO_EGG(1), day(2), NO_EGG(3)]))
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
  it('names the days that use it IN the confirm, before anything is removed', async () => {
    holdAPlan()
    eggIsUsedByTwoDays()
    const page = await mount()

    await click(button('Remove', rowFor(page, 'egg')))

    const confirm = rowFor(page, 'egg').querySelector('[data-testid="remove-confirm"]')
    expect(confirm?.textContent).toContain('Remove egg?')
    expect(confirm?.textContent).toContain('Fri Dec 25 and Sun Dec 27 of your plan use egg.')
    expect(deletePantryItem).not.toHaveBeenCalled() // the answer came first
    expect(page.querySelectorAll('[role="alertdialog"]')).toHaveLength(0) // and it is the one confirm there is

    await click(button('Yes, remove', rowFor(page, 'egg')))
    expect(deletePantryItem).toHaveBeenCalledWith(1) // it was never held back
  })

  it('says nothing for an item no plan day uses', async () => {
    holdAPlan()
    nothingIsUsed()
    const page = await mount()

    await click(button('Remove', rowFor(page, 'kiwi')))

    expect(rowFor(page, 'kiwi').querySelector('[data-testid="plan-impact"]')).toBeNull()
    await click(button('Yes, remove', rowFor(page, 'kiwi')))
    expect(deletePantryItem).toHaveBeenCalledWith(2)
  })

  it('says nothing, and does not ask the server about a plan, when there is no plan', async () => {
    const page = await mount()

    await click(button('Remove', rowFor(page, 'egg')))
    await click(button('Yes, remove', rowFor(page, 'egg')))

    expect(deletePantryItem).toHaveBeenCalledWith(1)
    expect(createMealPlan).not.toHaveBeenCalled()
  })

  it('does the same in the bulk confirm', async () => {
    holdAPlan()
    eggIsUsedByTwoDays()
    const page = await mount()

    await click(page.querySelector('input[aria-label="Select egg"]') as HTMLElement)
    await click(button('Remove 1 selected'))

    expect(page.textContent).toContain('Fri Dec 25 and Sun Dec 27 of your plan use egg.')
    expect(deletePantryItems).not.toHaveBeenCalled()
    await click(button('Yes, remove 1 item'))
    expect(deletePantryItems).toHaveBeenCalledWith([1])
  })

  it('Throw out asks, with the days, only when a plan day uses the item', async () => {
    holdAPlan()
    planReads(plan(FOUR), plan([day(0), NO_EGG(1), day(2), day(3)]))
    const page = await mount()

    await click(throwOutButtonFor(page, 'milk'))

    expect(logWaste).not.toHaveBeenCalled()
    expect(page.querySelector('[data-testid="throw-confirm"]')?.textContent).toContain(
      'Fri Dec 25 of your plan uses milk.',
    )
    await click(
      button('Yes, throw out', page.querySelector('[data-testid="throw-confirm"]') as HTMLElement),
    )
    expect(logWaste).toHaveBeenCalled()
  })

  it('Throw out stays one click when no plan day uses the item', async () => {
    holdAPlan()
    nothingIsUsed()
    const page = await mount()

    await click(throwOutButtonFor(page, 'milk'))

    expect(logWaste).toHaveBeenCalled()
  })

  it('Throw out all names the days in its confirm too', async () => {
    holdAPlan()
    eggIsUsedByTwoDays()
    const page = await mount()

    await click(button('Throw out all 2'))

    expect(page.textContent).toContain('of your plan use what you would throw out.')
    expect(logWaste).not.toHaveBeenCalled()
    await click(button('Yes, throw out 2'))
    expect(logWaste).toHaveBeenCalledTimes(2)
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

describe('searching the pantry', () => {
  const MANY = [
    row(1, 'egg', { category: 'dairy' }),
    row(2, 'kiwi', { category: 'fruit' }),
    row(3, 'cherry tomato', { category: 'vegetable' }),
    row(4, 'tomato', { category: 'vegetable', display_name: 'Tomatoes' }),
    row(5, 'milk', { ...EXPIRED, category: 'dairy' }),
  ]
  const search = (page: HTMLElement): HTMLInputElement =>
    page.querySelector('[data-testid="pantry-search"] input') as HTMLInputElement
  async function type(page: HTMLElement, text: string): Promise<void> {
    await act(async () => {
      const input = search(page)
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set?.call(input, text)
      input.dispatchEvent(new Event('input', { bubbles: true }))
    })
  }
  const shown = (page: HTMLElement): string[] =>
    [...page.querySelectorAll('input[aria-label^="Select "]')].map((i) =>
      (i.getAttribute('aria-label') ?? '').replace('Select ', ''),
    )

  beforeEach(() => {
    getPantry.mockResolvedValue({ items: MANY, count: MANY.length })
  })

  it('filters as you type, on name and category, and clearing restores the list', async () => {
    const page = await mount()
    expect(shown(page)).toHaveLength(4)

    await type(page, 'tomato')
    expect(shown(page).sort()).toEqual(['cherry tomato', 'Tomatoes'].sort())
    expect(page.querySelector('[data-testid="pantry-search-count"]')?.textContent).toBe(
      '2 of 5 shown',
    )

    await type(page, 'DAIRY') // the category, and not case-sensitive
    expect(shown(page)).toEqual(['egg'])
    expect(page.textContent).toContain('2 of 5 shown') // the egg, and the expired milk in its own panel

    await click(button('Clear', page.querySelector('[data-testid="pantry-search"]') ?? page))
    expect(shown(page)).toHaveLength(4)
    expect(page.querySelector('[data-testid="pantry-search-count"]')).toBeNull()
    expect(search(page).value).toBe('')
  })

  it('folds accents both ways: "jalapeno" finds "jalapeño", "creme fraiche" finds "Crème fraîche"', async () => {
    // Found 2027-01-02: the match key folds accents but the search box did not, and most keyboards cannot type them.
    getPantry.mockResolvedValue({
      items: [
        row(1, 'jalapeño', { category: 'vegetable' }),
        row(2, 'creme fraiche', { category: 'dairy', display_name: 'Crème fraîche' }),
        row(3, 'jalapeno relish', { category: 'condiment' }),
        row(4, 'kiwi', { category: 'fruit' }),
      ],
      count: 4,
    })
    const page = await mount()

    await type(page, 'jalapeno')
    expect(shown(page).sort()).toEqual(['jalapeno relish', 'jalapeño'].sort())
    await type(page, 'creme fraiche')
    expect(shown(page)).toEqual(['Crème fraîche'])
    await type(page, 'crème') // the accent typed against a name stored without one
    expect(shown(page)).toEqual(['Crème fraîche'])
    await type(page, 'jalapeño') // the accent typed against a name stored without one
    expect(shown(page).sort()).toEqual(['jalapeno relish', 'jalapeño'].sort())
  })

  it('says so when nothing matches, and never leaves a hidden selection behind', async () => {
    const page = await mount()
    await click(page.querySelector('input[aria-label="Select egg"]') as HTMLElement)
    expect(page.textContent).toContain('1 of 4 selected')

    await type(page, 'zzzz')
    expect(page.querySelector('[data-testid="pantry-no-match"]')?.textContent).toContain('zzzz')
    await type(page, '')
    expect(page.textContent).toContain('Select all 4') // the selection went when the list changed
  })

  it('"Select all" selects only what is shown', async () => {
    const page = await mount()
    await type(page, 'tomato')
    await click(page.querySelector('label input[type="checkbox"]') as HTMLElement)
    expect(page.textContent).toContain('2 of 2 selected')
  })

  it('has no search box on an empty pantry', async () => {
    getPantry.mockResolvedValue({ items: [], count: 0 })
    const page = await mount()
    expect(page.querySelector('[data-testid="pantry-search"]')).toBeNull()
  })
})

describe('adding an item by hand', () => {
  it('is reachable at the top, above the list, not after every row', async () => {
    const page = await mount()
    const form = page.querySelector('form[aria-label="Add an item"]') as HTMLElement
    const firstRow = page.querySelector('input[aria-label^="Select "]') as HTMLElement
    expect(form).not.toBeNull()
    expect(form.compareDocumentPosition(firstRow) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })
})
