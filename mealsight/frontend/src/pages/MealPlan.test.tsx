import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import type { Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '@/api/client'
import { MealPlan } from '@/pages/MealPlan'
import { BrowserProfileProvider } from '@/lib/browserProfileProvider'
import { PROFILE_STORAGE_KEY } from '@/lib/browserProfile'
import { ACTIVE_PLAN_STORAGE_KEY, PLAN_STORAGE_KEY } from '@/lib/planState'
import type {
  MealPlanRequest,
  MealPlanResult,
  PlanDaySpec,
  PlanOption,
  PlannedDay,
} from '@/types/mealPlan'
import type { GroceryList } from '@/types/pantry'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const createMealPlan = vi.fn()
const postCook = vi.fn()
vi.mock('@/api/cook', () => ({ postCook: (...a: unknown[]) => postCook(...a) }))
const getPantry = vi.fn()
vi.mock('@/api/pantry', async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  getPantry: (...a: unknown[]) => getPantry(...a) as unknown,
}))
const getPlanOptions = vi.fn()
vi.mock('@/api/mealPlan', () => ({
  createMealPlan: (...a: unknown[]) => createMealPlan(...a),
  getPlanOptions: (...a: unknown[]) => getPlanOptions(...a),
}))
const getGroceryList = vi.fn()
const putPlanGroceryList = vi.fn()
vi.mock('@/api/grocery', () => ({
  getGroceryList: (...a: unknown[]) => getGroceryList(...a),
  putPlanGroceryList: (...a: unknown[]) => putPlanGroceryList(...a),
  setItemChecked: vi.fn(),
}))

const option = (id: string, extra: Partial<PlanOption> = {}): PlanOption => ({
  recipe_id: id,
  name: `Option ${id}`,
  cuisine: 'thai',
  cook_time_minutes: 20,
  match_score: 0.7,
  can_cook: true,
  protein_type: null,
  missing_count: 0,
  ...extra,
})

function day(i: number, id = `r${i}`, extra: Partial<PlannedDay> = {}): PlannedDay {
  return {
    state: 'planned',
    day_index: i,
    date: `2026-12-${String(15 + i).padStart(2, '0')}`,
    locked: false,
    recipe_id: id,
    recipe_name: `Recipe ${id}`,
    cuisine: 'italian',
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

function planOf(days: MealPlanResult['days'], extra: Partial<MealPlanResult> = {}): MealPlanResult {
  return {
    days,
    start_date: '2026-12-15',
    today: '2026-12-13',
    timezone: 'UTC',
    pantry_fingerprint: 'aaa',
    pantry_size: 3,
    shared_ingredients: [],
    purchases_saved: 0,
    already_have: [],
    grocery_list: null,
    total_distinct_ingredients: 2,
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

const FIRST = planOf([day(0), day(1), day(2), day(3), day(4)])

const COOKED = {
  meal: {
    id: 42,
    recipe_id: 'r1',
    recipe_name: 'Recipe r1',
    cuisine: null,
    meal_type: null,
    date: '2026-12-16',
    rating: null,
    servings_made: 2,
    ingredients_used: null,
    notes: null,
    cooked_at: '2026-12-16T12:00:00',
  },
  deducted: [],
  skipped: [],
  preferences_before: null,
  preferences_after: null,
  pantry_deduction_error: null,
  idempotent_replay: false,
}

/** FIRST after day 1 was cooked: that day done, and the given later days now missing something. */
function afterCook(missing: Record<number, string[]>, cannotCook: number[] = []): MealPlanResult {
  return planOf(
    FIRST.days.map((d) => {
      if (d.day_index === 1)
        return { ...d, state: 'done', locked: true } as MealPlanResult['days'][number]
      if (d.state !== 'planned') return d
      return {
        ...d,
        missing_ingredient_names: missing[d.day_index] ?? d.missing_ingredient_names,
        can_cook: cannotCook.includes(d.day_index) ? false : d.can_cook,
      }
    }),
  )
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
        <BrowserProfileProvider>
          <MealPlan />
        </BrowserProfileProvider>
      </MemoryRouter>,
    )
  })
  return host
}

const button = (label: string, within: ParentNode = document): HTMLButtonElement | undefined =>
  [...within.querySelectorAll('button')].find((b) => b.textContent?.trim() === label)

async function click(el: HTMLElement | undefined): Promise<void> {
  if (!el) throw new Error('button not found')
  await act(async () => {
    el.click()
  })
}

const dayEl = (i: number): HTMLElement =>
  document.querySelector(`[data-testid="day-${i}"]`) as HTMLElement
const lastRequest = (): MealPlanRequest => createMealPlan.mock.calls.at(-1)?.[0] as MealPlanRequest

beforeEach(() => {
  localStorage.clear()
  createMealPlan.mockReset()
  getPlanOptions.mockReset()
  getGroceryList.mockReset()
  putPlanGroceryList.mockReset()
  getGroceryList.mockRejectedValue(
    new ApiError(404, { code: 'not_found', message: 'none', trace_id: null }),
  )
  putPlanGroceryList.mockImplementation((body: { plan_id: string }) =>
    Promise.resolve({
      id: 1,
      status: 'active',
      created_at: '2026-12-15T10:00:00',
      sections: [],
      plan: { ...body },
    }),
  )
  postCook.mockReset()
  postCook.mockResolvedValue(COOKED)
  getPantry.mockReset()
  getPantry.mockResolvedValue({ items: [], count: 0 })
})
afterEach(() => {
  if (root) act(() => root?.unmount())
  host?.remove()
  root = undefined
  host = undefined
})

describe('pre-fill from the profile', () => {
  beforeEach(() => {
    localStorage.setItem(
      PROFILE_STORAGE_KEY,
      JSON.stringify({
        dietary_restrictions: ['vegetarian'],
        disliked_ingredients: ['mushroom'],
        household_size: 4,
      }),
    )
  })

  it('opens with the profile’s values filled in and says where they came from', async () => {
    const page = await mount()

    const veg = page.querySelector('[aria-label="Restriction: Vegetarian"]') as HTMLInputElement
    expect(veg.checked).toBe(true)
    expect((page.querySelector('[aria-label="Servings"]') as HTMLInputElement).value).toBe('4')
    expect(
      (page.querySelector('[aria-label="Dislike: mushroom"]') as HTMLInputElement).checked,
    ).toBe(true)
    expect(page.querySelector('[data-testid="source-profile"]')?.textContent).toBe(
      'from your profile',
    )
    expect(page.querySelector('[data-testid="servings-source"]')).not.toBeNull()
  })

  it('sends the profile’s restrictions and dislikes with the request', async () => {
    createMealPlan.mockResolvedValue(FIRST)
    const page = await mount()

    await click(button('Generate plan', page))

    expect(lastRequest()).toMatchObject({
      servings: 4,
      dietary_restrictions: ['vegetarian'],
      disliked_ingredients: ['mushroom'],
    })
  })

  it('a per-plan override changes this plan and never the saved profile', async () => {
    createMealPlan.mockResolvedValue(FIRST)
    const page = await mount()
    const before = localStorage.getItem(PROFILE_STORAGE_KEY)

    await act(async () => {
      ;(page.querySelector('[aria-label="Restriction: Vegetarian"]') as HTMLInputElement).click()
    })
    expect(page.querySelector('[data-testid="source-dropped"]')?.textContent).toBe(
      'off for this plan',
    )
    await click(button('Generate plan', page))

    expect(lastRequest().dietary_restrictions).toEqual([])
    expect(localStorage.getItem(PROFILE_STORAGE_KEY)).toBe(before)

    await click(button('Reset to my profile', page))
    expect(
      (page.querySelector('[aria-label="Restriction: Vegetarian"]') as HTMLInputElement).checked,
    ).toBe(true)
  })
})

describe('days are real dates', () => {
  it('leads every day with its date, not "Day 1"', async () => {
    createMealPlan.mockResolvedValue(FIRST)
    const page = await mount()
    await click(button('Generate plan', page))

    expect(dayEl(0).textContent).toContain('Tue Dec 15')
    expect(dayEl(4).textContent).toContain('Sat Dec 19')
    expect(page.textContent).not.toMatch(/Day \d/)
    expect(page.querySelector('[data-testid="plan-range"]')?.textContent).toContain('Tue Dec 15')
  })

  it('a one-day plan names one date and does not report ingredients "shared across days"', async () => {
    createMealPlan.mockResolvedValue(planOf([day(0, 'r0')]))
    const page = await mount()
    await click(button('Generate plan', page))

    const range = page.querySelector('[data-testid="plan-range"]')?.textContent ?? ''
    expect(range).toContain('Tue Dec 15')
    expect(range).not.toMatch(/Dec \d+ to /)
    expect(range).not.toContain('shared across days')
    expect(range).toMatch(/to buy\.$/)
  })

  it('shows an expiring ingredient with the date it expires and the day it is used', async () => {
    const plan = planOf([
      day(0, 'r0', {
        uses_expiring_ingredient_names: ['spinach'],
        expiring_uses: [{ name: 'spinach', expires_on: '2026-12-16' }],
      }),
    ])
    createMealPlan.mockResolvedValue(plan)
    const page = await mount()
    await click(button('Generate plan', page))

    expect(dayEl(0).querySelector('[data-testid="expiring-line"]')?.textContent).toBe(
      'Uses expiring spinach (expires Wed Dec 16) — cooked Tue Dec 15',
    )
  })
})

describe('lock, swap, remove, re-roll', () => {
  async function withPlan(): Promise<HTMLElement> {
    createMealPlan.mockResolvedValueOnce(FIRST)
    const page = await mount()
    await click(button('Generate plan', page))
    return page
  }

  it('re-rolling keeps locked days and re-chooses the rest, excluding what they were', async () => {
    const page = await withPlan()
    await click(button('Lock', dayEl(0)))
    await click(button('Lock', dayEl(3)))
    expect(dayEl(0).textContent).toContain('locked')
    createMealPlan.mockResolvedValueOnce(
      planOf([day(0), day(1, 'x1'), day(2, 'x2'), day(3), day(4, 'x4')]),
    )

    await click(button('Re-roll unlocked days', page))

    const req = lastRequest()
    expect(req.day_specs?.map((s) => s.state)).toEqual(['locked', 'open', 'open', 'locked', 'open'])
    expect(req.day_specs?.[0]).toMatchObject({ recipe_id: 'r0' })
    expect(req.exclude_recipe_ids).toEqual(['r1', 'r2', 'r4'])
    expect(dayEl(1).textContent).toContain('Recipe x1')
    expect(dayEl(0).textContent).toContain('Recipe r0') // untouched
    expect(dayEl(0).textContent).toContain('locked') // and still locked
  })

  it('Swap opens a picker of the eligible recipes, cookable first, without changing the plan', async () => {
    await withPlan()
    getPlanOptions.mockResolvedValueOnce({
      options: [option('a'), option('b', { can_cook: false, missing_count: 3 })],
      considered: 9,
    })

    await click(button('Swap', dayEl(2)))

    const picker = dayEl(2).querySelector('[data-testid="swap-picker"]')
    expect(picker?.textContent).toContain('Choose a recipe for Thu Dec 17')
    expect(picker?.textContent).toContain('Can cook now (1)')
    expect(picker?.textContent).toContain('Needs shopping (1)')
    expect(picker?.textContent).toContain('3 to buy')
    // Every recipe already in the plan is excluded from the list the server is asked for.
    expect(getPlanOptions.mock.calls[0]?.[0].exclude_recipe_ids).toEqual([
      'r0',
      'r1',
      'r2',
      'r3',
      'r4',
    ])
    expect(createMealPlan).toHaveBeenCalledTimes(1) // only the original plan: nothing was re-planned
  })

  it('choosing a recipe replaces that day only and locks it', async () => {
    await withPlan()
    getPlanOptions.mockResolvedValueOnce({ options: [option('a'), option('b')], considered: 2 })
    await click(button('Swap', dayEl(2)))
    createMealPlan.mockResolvedValueOnce(planOf([day(0), day(1), day(2, 'a'), day(3), day(4)]))

    const choose = dayEl(2).querySelectorAll('[data-testid="swap-picker"] li button')[0]
    await click(choose as HTMLElement)

    const req = lastRequest()
    expect(req.day_specs?.map((x) => x.state)).toEqual([
      'locked',
      'locked',
      'locked',
      'locked',
      'locked',
    ])
    expect(req.day_specs?.[2]).toMatchObject({ recipe_id: 'a', recipe_name: 'Option a' })
    expect(dayEl(2).textContent).toContain('Recipe a')
    expect(dayEl(2).textContent).toContain('locked') // a deliberate choice is not re-rolled away
    expect(dayEl(2).querySelector('[data-testid="swap-picker"]')).toBeNull()
  })

  it('the filter narrows the list and says it is not a search when nothing matches', async () => {
    await withPlan()
    getPlanOptions.mockResolvedValueOnce({
      options: [option('a', { name: 'Green curry' }), option('b', { name: 'Pad thai' })],
      considered: 2,
    })
    await click(button('Swap', dayEl(2)))
    const input = dayEl(2).querySelector('input[aria-label="Filter recipes"]') as HTMLInputElement
    const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set
    await act(async () => {
      set?.call(input, 'curry')
      input.dispatchEvent(new Event('input', { bubbles: true }))
    })
    expect(dayEl(2).querySelectorAll('[data-testid="swap-picker"] li').length).toBe(1)
    await act(async () => {
      set?.call(input, 'pizza')
      input.dispatchEvent(new Event('input', { bubbles: true }))
    })
    expect(dayEl(2).querySelector('[data-testid="picker-no-match"]')?.textContent).toContain(
      'not a search',
    )
  })

  it('a day with no alternative says so in the picker and leaves the plan alone', async () => {
    await withPlan()
    getPlanOptions.mockResolvedValueOnce({ options: [], considered: 0 })

    await click(button('Swap', dayEl(2)))

    expect(dayEl(2).querySelector('[data-testid="picker-empty"]')?.textContent).toContain(
      'No other recipe fits this day',
    )
    expect(dayEl(2).textContent).toContain('Recipe r2')
    expect(createMealPlan).toHaveBeenCalledTimes(1)
  })

  it('removing a day turns it into "Not cooking" and keeps the others', async () => {
    await withPlan()
    createMealPlan.mockResolvedValueOnce(
      planOf([
        day(0),
        { state: 'off', day_index: 1, date: '2026-12-16', locked: false },
        day(2),
        day(3),
        day(4),
      ]),
    )

    await click(button('Remove', dayEl(1)))

    expect(lastRequest().day_specs?.map((s) => s.state)).toEqual([
      'locked',
      'off',
      'locked',
      'locked',
      'locked',
    ])
    expect(dayEl(1).textContent).toContain('Not cooking')
    expect(dayEl(1).textContent).toContain('Wed Dec 16')
    expect(button('Add a meal back', dayEl(1))).toBeDefined()
  })
})

describe('persistence', () => {
  it('a plan survives a reload, with its locks', async () => {
    createMealPlan.mockResolvedValueOnce(FIRST)
    const page = await mount()
    await click(button('Generate plan', page))
    await click(button('Lock', dayEl(1)))
    expect(localStorage.getItem(PLAN_STORAGE_KEY)).not.toBeNull()
    act(() => root?.unmount())
    host?.remove()

    createMealPlan.mockResolvedValue(FIRST) // the courtesy re-check on the way back
    const again = await mount()

    expect(dayEl(1).textContent).toContain('Recipe r1')
    expect(dayEl(1).textContent).toContain('locked')
    expect(dayEl(0).textContent).not.toContain('locked')
    expect(button('Start a new plan', again)).toBeDefined()
  })

  it('on the way back the plan is re-checked with every day kept and nothing re-chosen', async () => {
    createMealPlan.mockResolvedValueOnce(FIRST)
    const page = await mount()
    await click(button('Generate plan', page))
    act(() => root?.unmount())
    host?.remove()
    createMealPlan.mockClear()
    createMealPlan.mockResolvedValue(FIRST)

    await mount()

    expect(createMealPlan).toHaveBeenCalledTimes(1)
    expect(lastRequest().day_specs?.every((s) => s.state === 'locked')).toBe(true)
  })

  it('says so when the pantry changed since the plan was made, and updates only if asked', async () => {
    createMealPlan.mockResolvedValueOnce(FIRST)
    const page = await mount()
    await click(button('Generate plan', page))
    act(() => root?.unmount())
    host?.remove()
    const changed = planOf(
      FIRST.days.map((d) =>
        d.state === 'planned' && d.day_index === 1
          ? { ...d, can_cook: false, missing_ingredient_names: ['saffron'] }
          : d,
      ),
      { total_distinct_ingredients: 5 },
    )
    createMealPlan.mockResolvedValue(changed)

    const again = await mount()

    const notice = again.querySelector('[data-testid="pantry-drift"]')
    expect(notice?.textContent).toContain('You would now buy 5 distinct ingredients instead of 2')
    expect(again.querySelector('[data-testid="plan-range"]')?.textContent).toContain('2')
    await click(button('Refresh this plan', again))
    expect(again.querySelector('[data-testid="pantry-drift"]')).toBeNull()
    expect(again.querySelector('[data-testid="plan-range"]')?.textContent).toContain('5')
  })

  it('refreshes a plan drafted the old way: its stored list is unrounded, worded the old way and has no amount', async () => {
    const carrot = (written: 'old' | 'now') => ({
      name: 'carrot',
      quantities: [{ quantity: written === 'old' ? 0.25 : 1, unit: null }],
      needed_for: ['Soup'],
      importance: 'important' as const,
      section: 'produce' as const,
      is_staple: false,
      verify_note: null,
      checked: false,
      quantity_text: written === 'old' ? '0.25 carrot' : '1 carrot',
      ...(written === 'now' ? { amount_text: '1' } : {}),
    })
    const listOf = (written: 'old' | 'now') => ({
      id: 0,
      status: 'plan',
      created_at: '',
      sections: [{ section: 'produce' as const, items: [carrot(written)] }],
    })
    // Written as the old code stored it: names-only fingerprint, an unrounded list, no amount_text.
    const old = planOf(FIRST.days, {
      pantry_fingerprint: 'a1b2c3d4e5f6',
      grocery_list: listOf('old'),
    })
    localStorage.setItem(
      PLAN_STORAGE_KEY,
      JSON.stringify({
        version: 1,
        savedAt: '',
        settings: {
          days: '5',
          servings: '2',
          startDate: '2026-12-15',
          restrictions: [],
          avoidText: '',
          dislikes: [],
          maxCookTime: '',
        },
        plan: old,
        locks: [],
        cooked: {},
        checked: [],
      }),
    )
    // The pantry is exactly as it was; only the way the list is written has moved on.
    createMealPlan.mockResolvedValue(
      planOf(FIRST.days, { pantry_fingerprint: 'a1b2c3d4e5f6', grocery_list: listOf('now') }),
    )

    const page = await mount()

    expect(page.querySelector('[data-testid="plan-shopping-list"]')?.textContent).toContain('0.25')
    expect(page.querySelector('[data-testid="pantry-drift"]')).not.toBeNull()
    await click(button('Refresh this plan', page))
    const shown = page.querySelector('[data-testid="plan-shopping-list"]')?.textContent ?? ''
    expect(shown).toContain('Carrot')
    expect(shown).not.toContain('0.25')
    expect(page.querySelector('[data-testid="pantry-drift"]')).toBeNull()
  })

  it('stays quiet when only the pantry hash changed and nothing the plan shows did', async () => {
    createMealPlan.mockResolvedValueOnce(FIRST)
    const page = await mount()
    await click(button('Generate plan', page))
    act(() => root?.unmount())
    host?.remove()
    createMealPlan.mockResolvedValue(
      planOf(FIRST.days, { pantry_fingerprint: 'zzz', pantry_size: 50 }),
    )

    const again = await mount()

    expect(again.querySelector('[data-testid="pantry-drift"]')).toBeNull()
  })

  it('raises the notice for a change in quantity alone, then shows what now runs out once updated', async () => {
    createMealPlan.mockResolvedValueOnce(FIRST)
    const page = await mount()
    await click(button('Generate plan', page))
    act(() => root?.unmount())
    host?.remove()
    const eggs = { name: 'Eggs', need: 2, left: 0, short_by: 2, unit: null, used_by: [0] }
    createMealPlan.mockResolvedValue(
      planOf(
        FIRST.days.map((d) =>
          d.state === 'planned' && d.day_index === 1
            ? { ...d, can_cook: false, runs_out: [eggs], runs_out_when_cooked: [eggs] }
            : d,
        ),
        { readiness: { planned_days: 5, cookable_days: 4, needs_shopping_days: [1] } },
      ),
    )

    const again = await mount()

    expect(again.querySelector('[data-testid="pantry-drift"]')).not.toBeNull()
    await click(button('Refresh this plan', again))
    expect(again.querySelector('[data-testid="runs-out"]')?.textContent).toContain('Eggs runs out')
    expect(again.querySelector('[data-testid="plan-readiness"]')?.textContent).toContain('4')
  })

  it('shows a recipe that no longer exists as removed, and offers swap and remove', async () => {
    createMealPlan.mockResolvedValueOnce(FIRST)
    const page = await mount()
    await click(button('Generate plan', page))
    act(() => root?.unmount())
    host?.remove()
    createMealPlan.mockResolvedValue(
      planOf([
        day(0),
        {
          state: 'unavailable',
          day_index: 1,
          date: '2026-12-16',
          locked: true,
          recipe_id: 'r1',
          recipe_name: 'Recipe r1',
          reason: 'This recipe is no longer in the recipe database. Swap the day or remove it.',
        },
        day(2),
        day(3),
        day(4),
      ]),
    )

    await mount()

    expect(dayEl(1).textContent).toContain('recipe removed')
    expect(dayEl(1).textContent).toContain('no longer in the recipe database')
    expect(button('Swap', dayEl(1))).toBeDefined()
    expect(button('Remove', dayEl(1))).toBeDefined()
  })

  it('says the recipe service is unreachable when the stored plan cannot be re-checked, and keeps the plan', async () => {
    createMealPlan.mockResolvedValueOnce(FIRST)
    const page = await mount()
    await click(button('Generate plan', page))
    act(() => root?.unmount())
    host?.remove()
    createMealPlan.mockRejectedValue(
      new ApiError(503, {
        code: 'service_unavailable',
        message: 'The recipe service is unavailable right now, so this could not be done.',
        trace_id: null,
      }),
    )

    const again = await mount()

    // The stored days still show (nothing was changed to "recipe removed"), and the page says what happened.
    expect(dayEl(1).textContent).not.toContain('recipe removed')
    const notice = again.querySelector('[data-testid="plan-unreachable"]')
    expect(notice?.textContent).toContain('recipe service is unavailable')
    expect(notice?.textContent).toContain('could not be checked')
  })

  it('tells the server how many days could not be read, so an update built from nothing is refused', async () => {
    createMealPlan.mockResolvedValueOnce(
      planOf([
        day(0),
        {
          state: 'unavailable',
          day_index: 1,
          date: '2026-12-16',
          locked: true,
          recipe_id: 'r1',
          recipe_name: 'Recipe r1',
          reason: 'This recipe is no longer in the recipe database. Swap the day or remove it.',
        },
        day(2),
        day(3),
        day(4),
      ]),
    )
    const page = await mount()
    await click(button('Generate plan', page))
    await click(button('Confirm this plan', page))

    const body = putPlanGroceryList.mock.calls[0]?.[0]
    expect(body.unresolved_days).toBe(1)
  })

  it('a stored plan that is not a plan is ignored, and the page still opens', async () => {
    localStorage.setItem(PLAN_STORAGE_KEY, '{"version":1,"plan":{"days":[{"state":"nope"}]}}')

    const page = await mount()

    expect(button('Generate plan', page)).toBeDefined()
    expect(createMealPlan).not.toHaveBeenCalled()
  })
})

describe('cooking a planned day', () => {
  async function withPlan(): Promise<HTMLElement> {
    createMealPlan.mockResolvedValueOnce(FIRST)
    const page = await mount()
    await click(button('Generate plan', page))
    return page
  }

  async function cookDay(index: number): Promise<void> {
    await click(button('Cook', dayEl(index)))
    await click(button('Cook This', dayEl(index)))
  }

  it('goes through the existing /api/cook, once, with a key that is the same for this planned day', async () => {
    await withPlan()
    createMealPlan.mockResolvedValueOnce(afterCook({}))

    await cookDay(1)

    expect(postCook).toHaveBeenCalledTimes(1)
    expect(postCook.mock.calls[0]?.[0]).toMatchObject({
      recipe_id: 'r1',
      servings_made: 2,
      idempotency_key: 'plan:2026-12-15:1:r1',
    })
  })

  it('shows the day as cooked, with no way to cook it again', async () => {
    await withPlan()
    createMealPlan.mockResolvedValueOnce(afterCook({}))

    await cookDay(1)

    expect(dayEl(1).textContent).toContain('cooked')
    expect(dayEl(1).querySelector('[data-testid="cooked-line"]')).not.toBeNull()
    expect(button('Cook', dayEl(1))).toBeUndefined()
    expect(button('Swap', dayEl(1))).toBeUndefined()
  })

  it('re-checks only the later days against the pantry, keeping every recipe', async () => {
    await withPlan()
    createMealPlan.mockResolvedValueOnce(afterCook({}))

    await cookDay(1)

    const req = lastRequest()
    expect(req.day_specs?.map((x) => x.state)).toEqual([
      'locked',
      'done',
      'locked',
      'locked',
      'locked',
    ])
    expect(req.exclude_recipe_ids).toBeUndefined()
  })

  it('says which later days it broke, and how long the check took, without changing the plan', async () => {
    await withPlan()
    createMealPlan.mockResolvedValueOnce(afterCook({ 3: ['egg'] }))

    await cookDay(1)

    const notice = document.querySelector('[data-testid="after-cook"]')
    expect(notice?.textContent).toContain('Cooking Wed Dec 16 changed 1 later day.')
    expect(notice?.querySelector('[data-testid="affected-row"]')?.textContent).toContain(
      'Fri Dec 18, Recipe r3: now needs egg.',
    )
    expect(notice?.querySelector('[data-testid="after-cook-timing"]')?.textContent).toMatch(
      /Checked 3 days against your pantry in \d+\.\ds\./,
    )
    // nothing was rearranged: the broken day still shows its recipe, with a note saying why
    expect(dayEl(3).textContent).toContain('Recipe r3')
    expect(dayEl(3).querySelector('[data-testid="affected-note"]')?.textContent).toContain(
      'used up egg',
    )
  })

  it('does not call the plan changed when nothing later is affected', async () => {
    await withPlan()
    createMealPlan.mockResolvedValueOnce(afterCook({}))

    await cookDay(1)

    expect(document.querySelector('[data-testid="after-cook"]')?.textContent).toContain(
      "doesn't change any day after it",
    )
    expect(button('Re-plan the affected day')).toBeUndefined()
  })

  it('the fresh numbers are adopted at once, with every recipe kept: there is no list to refresh by hand', async () => {
    await withPlan()
    const fresh = afterCook({ 3: ['egg'] })
    createMealPlan.mockResolvedValueOnce({ ...fresh, total_distinct_ingredients: 9 })

    await cookDay(1)

    expect(button('Refresh this plan')).toBeUndefined()
    expect(document.querySelector('[data-testid="plan-range"]')?.textContent).toContain('9')
    expect(document.querySelector('[data-testid="after-cook"]')?.textContent).toContain(
      "This plan's shopping list is up to date.",
    )
    expect(dayEl(3).textContent).toContain('Recipe r3')
  })

  async function cookOnConfirmedPlan(fresh: ReturnType<typeof afterCook>): Promise<void> {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(new Date('2026-12-14T12:00:00Z')) // inside the plan, as the other confirmed-plan tests do
    NOTHING_ON_THE_LIST()
    const page = await withPlan()
    await click(button('Confirm this plan', page))
    getGroceryList.mockResolvedValue(
      withGrocery({ plan: { ...putPlanGroceryList.mock.calls[0]?.[0] } }),
    )
    putPlanGroceryList.mockClear()
    createMealPlan.mockResolvedValueOnce(fresh)
    await cookDay(1)
    expect(putPlanGroceryList).not.toHaveBeenCalled() // nothing is sent behind the user's back
  }

  it('on a confirmed plan whose list changed, the notice does not say "up to date" over the pending banner', async () => {
    // Found 2026-12-27: "The shopping list is up to date." sat directly above "changes pending". The notice
    // spoke for the plan's own list, the banner for the Grocery list, which only updates when the user says so.
    const egg = {
      name: 'egg',
      quantities: [{ quantity: 2, unit: null }],
      needed_for: ['Recipe r3'],
      importance: 'important' as const,
      section: 'dairy' as const,
      is_staple: false,
      verify_note: null,
      checked: false,
    }
    await cookOnConfirmedPlan({
      ...afterCook({ 3: ['egg'] }),
      grocery_list: {
        id: 0,
        status: 'plan',
        created_at: '',
        sections: [{ section: 'dairy', items: [egg] }],
      },
    })

    const notice = document.querySelector('[data-testid="after-cook"]')?.textContent ?? ''
    expect(notice).toContain('Cooking Wed Dec 16 changed 1 later day.')
    expect(notice).not.toMatch(/up to date/i)
    expect(document.querySelector('[data-testid="pending-changes"]')?.textContent).toContain(
      'changed since the Grocery list was last updated',
    )
  })

  it('on a confirmed plan whose list did not change, the notice says the Grocery list is up to date and there is no banner', async () => {
    await cookOnConfirmedPlan(afterCook({}))

    expect(document.querySelector('[data-testid="after-cook"]')?.textContent).toContain(
      'The Grocery list is up to date.',
    )
    expect(document.querySelector('[data-testid="pending-changes"]')).toBeNull()
  })

  it('Re-plan opens only the affected days the user has not locked, and excludes what they were', async () => {
    await withPlan()
    await click(button('Lock', dayEl(4)))
    createMealPlan.mockResolvedValueOnce(afterCook({ 2: ['egg'], 3: ['egg'] }))
    await cookDay(1)
    createMealPlan.mockResolvedValueOnce(
      planOf([day(0), { ...afterCook({}).days[1]! }, day(2, 'n2'), day(3, 'n3'), day(4)]),
    )

    await click(button('Re-plan the 2 affected days'))

    const req = lastRequest()
    expect(req.day_specs?.map((x) => x.state)).toEqual(['locked', 'done', 'open', 'open', 'locked'])
    expect(req.exclude_recipe_ids).toEqual(['r2', 'r3'])
    expect(dayEl(2).textContent).toContain('Recipe n2')
    expect(document.querySelector('[data-testid="after-cook"]')).toBeNull()
  })

  it('a locked day that broke is reported, and a re-plan leaves it exactly as it is', async () => {
    await withPlan()
    await click(button('Lock', dayEl(3)))
    createMealPlan.mockResolvedValueOnce(afterCook({ 2: ['egg'], 3: ['egg'] }))
    await cookDay(1)

    const rows = [...document.querySelectorAll('[data-testid="affected-row"]')].map(
      (r) => r.textContent,
    )
    expect(rows[1]).toContain('Locked, so a re-plan will leave it as it is.')
    createMealPlan.mockResolvedValueOnce(afterCook({ 2: ['egg'], 3: ['egg'] }))

    await click(button('Re-plan the affected day'))

    const specs = lastRequest().day_specs
    expect(specs?.[3]).toMatchObject({ state: 'locked', recipe_id: 'r3' }) // kept, not opened
    expect(specs?.[2]).toMatchObject({ state: 'open' })
    expect(dayEl(3).textContent).toContain('Recipe r3')
  })

  it('when only locked days broke there is nothing to re-plan', async () => {
    await withPlan()
    await click(button('Lock', dayEl(3)))
    createMealPlan.mockResolvedValueOnce(afterCook({ 3: ['egg'] }))

    await cookDay(1)

    expect(button('Re-plan the affected day')).toBeUndefined()
    expect(button('Leave the plan as it is')).toBeDefined()
  })

  it('a cooked day survives a reload, remembering which server meal it became', async () => {
    await withPlan()
    createMealPlan.mockResolvedValueOnce(afterCook({}))
    await cookDay(1)
    const stored = JSON.parse(localStorage.getItem(PLAN_STORAGE_KEY) ?? '{}')
    expect(stored.cooked['1']).toMatchObject({ meal_id: 42 })
    act(() => root?.unmount())
    host?.remove()
    createMealPlan.mockResolvedValue(afterCook({}))

    await mount()

    expect(dayEl(1).textContent).toContain('cooked')
    expect(button('Cook', dayEl(1))).toBeUndefined()
  })
})

describe('is there enough of what you have', () => {
  it('a planned day shows the shared sufficiency note, and a day without one shows none', async () => {
    const plan = planOf([
      day(0, 'r0', {
        sufficiency: {
          servings: 2,
          checked_count: 1,
          not_checked_count: 3,
          short: [
            {
              name: 'Eggs',
              importance: 'critical',
              status: 'short',
              need: 3,
              have: 1,
              unit: null,
              note: 'Eggs: have 1 of 3',
            },
          ],
          not_checked: [],
        },
      }),
      day(1),
    ])
    createMealPlan.mockResolvedValueOnce(plan)
    const page = await mount()
    await click(button('Generate plan', page))

    expect(dayEl(0).querySelector('[data-testid="sufficiency-short"]')?.textContent).toContain(
      'Eggs: have 1 of 3',
    )
    expect(dayEl(0).textContent).toContain('can cook') // shown, never a gate
    expect(dayEl(1).querySelector('[data-testid="sufficiency"]')).toBeNull()
  })
})

const NOTHING_ON_THE_LIST = () =>
  getGroceryList.mockRejectedValue(
    new ApiError(404, { code: 'not_found', message: 'none', trace_id: null }),
  )

const withGrocery = (extra: Partial<GroceryList>): GroceryList => ({
  id: 9,
  status: 'active',
  created_at: '2026-12-15T10:00:00',
  sections: [
    {
      section: 'produce',
      items: [
        {
          name: 'leek',
          quantities: [],
          needed_for: [],
          importance: 'important',
          section: 'produce',
          is_staple: false,
          verify_note: null,
          checked: true,
        },
      ],
    },
  ],
  ...extra,
})

describe('confirming a plan', () => {
  // The fixture plan is dated Dec 15-19 2026: pin the clock so it is not "past" whenever this suite runs.
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(new Date('2026-12-14T12:00:00Z'))
  })
  afterEach(() => vi.useRealTimers())

  async function draft(): Promise<HTMLElement> {
    createMealPlan.mockResolvedValueOnce(FIRST)
    const page = await mount()
    await click(button('Generate plan', page))
    return page
  }

  it('a new plan is a draft, and says what confirming does and that the list is shared', async () => {
    const page = await draft()
    expect(page.querySelector('[data-testid="plan-status"]')?.textContent).toContain('draft')
    expect(page.querySelector('[data-testid="plan-shared-line"]')?.textContent).toContain(
      'shared with everyone using this demo',
    )
  })

  it('confirming with nothing on the Grocery list sends the plan and makes it the active one', async () => {
    NOTHING_ON_THE_LIST()
    const page = await draft()

    await click(button('Confirm this plan', page))

    const body = putPlanGroceryList.mock.calls[0]?.[0]
    expect(body).toMatchObject({ start_date: '2026-12-15', end_date: '2026-12-19', day_count: 5 })
    expect(body.recipes).toEqual(['Recipe r0', 'Recipe r1', 'Recipe r2', 'Recipe r3', 'Recipe r4'])
    expect(page.querySelector('[data-testid="plan-status"]')?.textContent).toContain('confirmed')
    // The plan moved from the draft slot to the active one.
    expect(localStorage.getItem(PLAN_STORAGE_KEY)).toBeNull()
    expect(JSON.parse(localStorage.getItem(ACTIVE_PLAN_STORAGE_KEY) ?? '{}').confirmed.planId).toBe(
      body.plan_id,
    )
    // A confirmed plan does not show a second copy of the shopping list.
    expect(page.querySelector('[data-testid="plan-shopping-list"]')?.textContent).not.toContain(
      'Need to buy',
    )
  })

  it('asks before replacing a list that is there, naming what it contains', async () => {
    getGroceryList.mockResolvedValue(
      withGrocery({
        plan: {
          plan_id: 'old',
          start_date: '2026-12-08',
          end_date: '2026-12-12',
          day_count: 5,
          recipes: ['Pierogi', 'Pad Thai', 'Dal', 'Risotto'],
        },
      }),
    )
    const page = await draft()

    await click(button('Confirm this plan', page))

    const prompt = page.querySelector('[data-testid="replace-prompt"]')?.textContent ?? ''
    expect(prompt).toContain('Pierogi, Pad Thai, Dal and 1 more')
    expect(prompt).toContain('1 item, 1 ticked off')
    expect(putPlanGroceryList).not.toHaveBeenCalled()

    await click(button('Keep it', page))
    expect(putPlanGroceryList).not.toHaveBeenCalled()
    expect(page.querySelector('[data-testid="replace-prompt"]')).toBeNull()

    await click(button('Confirm this plan', page))
    await click(button('Replace it', page))
    expect(putPlanGroceryList).toHaveBeenCalledTimes(1)
    expect(page.querySelector('[data-testid="plan-status"]')?.textContent).toContain('confirmed')
  })

  it('a list a recommendation made is named as such in the question', async () => {
    getGroceryList.mockResolvedValue(withGrocery({ plan: null }))
    const page = await draft()
    await click(button('Confirm this plan', page))
    expect(page.querySelector('[data-testid="replace-prompt"]')?.textContent).toContain(
      'made by a recommendation',
    )
  })

  const handLine = (
    name: string,
    extra: Partial<GroceryList['sections'][number]['items'][number]> = {},
  ) => ({
    name,
    quantities: [],
    needed_for: [] as string[],
    importance: 'important' as const,
    section: 'produce' as const,
    is_staple: false,
    verify_note: null,
    checked: false,
    manual: true,
    ...extra,
  })

  it('a list holding only hand-added lines is not called "made by a recommendation", and says they stay', async () => {
    // Found 2026-12-27: the prompt said "made by a recommendation" about a list the user wrote by hand.
    getGroceryList.mockResolvedValue(
      withGrocery({
        plan: null,
        sections: [{ section: 'produce', items: [handLine('milk'), handLine('paper towel')] }],
      }),
    )
    const page = await draft()
    await click(button('Confirm this plan', page))

    const prompt = page.querySelector('[data-testid="replace-prompt"]')?.textContent ?? ''
    expect(prompt).toContain('which you wrote by hand (2 items)')
    expect(prompt).not.toContain('made by a recommendation')
    expect(prompt).toContain('The lines you added by hand would stay on it.')
  })

  it("a list with both says how many lines are the user's own", async () => {
    getGroceryList.mockResolvedValue(
      withGrocery({
        plan: null,
        sections: [
          {
            section: 'produce',
            items: [handLine('milk'), handLine('leek', { manual: false, needed_for: ['Soup'] })],
          },
        ],
      }),
    )
    const page = await draft()
    await click(button('Confirm this plan', page))

    expect(page.querySelector('[data-testid="replace-prompt"]')?.textContent).toContain(
      'from a recommendation, plus 1 line you added by hand (2 items)',
    )
  })

  it('a list a recommendation made does not claim any hand-added lines stay', async () => {
    getGroceryList.mockResolvedValue(withGrocery({ plan: null }))
    const page = await draft()
    await click(button('Confirm this plan', page))
    expect(page.querySelector('[data-testid="replace-prompt"]')?.textContent).not.toContain(
      'by hand',
    )
  })

  /** A draft confirmed with nothing on the Grocery list, as the user would do it. */
  async function confirmedPlan(): Promise<{ page: HTMLElement; planId: string }> {
    NOTHING_ON_THE_LIST()
    const page = await draft()
    await click(button('Confirm this plan', page))
    const planId = putPlanGroceryList.mock.calls[0]?.[0].plan_id as string
    getGroceryList.mockResolvedValue(
      withGrocery({ plan: { ...putPlanGroceryList.mock.calls[0]?.[0] } }),
    )
    putPlanGroceryList.mockClear()
    return { page, planId }
  }
  const CONTROLS = [
    'Lock',
    'Unlock',
    'Swap',
    'Remove',
    'Cook once, eat twice',
    'Re-roll unlocked days',
  ]
  const controlsIn = (root: ParentNode): string[] =>
    [...root.querySelectorAll('button')]
      .map((b) => b.textContent?.trim() ?? '')
      .filter((text) => CONTROLS.includes(text))
  const swapDayTwo = async (): Promise<void> => {
    getPlanOptions.mockResolvedValueOnce({ options: [option('a')], considered: 1 })
    await click(button('Swap', dayEl(2)))
    createMealPlan.mockResolvedValueOnce(
      planOf([day(0), day(1), day(2, 'a'), day(3), day(4)], {
        grocery_list: {
          id: 0,
          status: 'plan',
          created_at: '2026-12-15T10:00:00',
          sections: [],
        },
      }),
    )
    await click(
      dayEl(2).querySelectorAll('[data-testid="swap-picker"] li button')[0] as HTMLElement,
    )
  }

  it('a draft keeps every per-day control on every card', async () => {
    const page = await draft()

    for (let i = 0; i < 5; i++) expect(controlsIn(dayEl(i)).length).toBeGreaterThanOrEqual(3)
    expect(controlsIn(page)).toContain('Re-roll unlocked days')
    expect(button('Edit plan', page)).toBeUndefined()
  })

  it('a confirmed plan reads as settled: every day the same, no lock marks, no per-day controls', async () => {
    localStorage.clear()
    const { page } = await confirmedPlan()

    for (let i = 0; i < 5; i++) {
      expect(controlsIn(dayEl(i))).toEqual([])
      expect(dayEl(i).textContent).not.toContain('locked')
      // What a settled plan is for stays: cooking the day.
      expect(button('Cook', dayEl(i))).toBeDefined()
    }
    expect(controlsIn(page)).toEqual([])
    expect(button('Edit plan', page)).toBeDefined()
  })

  it('a day that was locked in the draft looks like every other once the plan is settled', async () => {
    createMealPlan.mockResolvedValueOnce(FIRST)
    NOTHING_ON_THE_LIST()
    const page = await mount()
    await click(button('Generate plan', page))
    await click(button('Lock', dayEl(1)))
    expect(dayEl(1).textContent).toContain('locked')

    await click(button('Confirm this plan', page))

    expect(dayEl(1).textContent).not.toContain('locked')
    expect(dayEl(0).innerHTML.replace(/Recipe r0/g, 'X')).toBeTruthy()
    for (let i = 0; i < 5; i++) expect(dayEl(i).textContent).not.toContain('locked')
    // The lock is kept, not lost: editing shows it again.
    await click(button('Edit plan', page))
    expect(dayEl(1).textContent).toContain('locked')
  })

  it('"Edit plan" reveals the controls and "Done editing" settles the view again, closing what was open', async () => {
    const { page } = await confirmedPlan()

    await click(button('Edit plan', page))
    expect(button('Done editing', page)).toBeDefined()
    for (let i = 0; i < 5; i++) expect(controlsIn(dayEl(i)).length).toBeGreaterThanOrEqual(3)
    expect(controlsIn(page)).toContain('Re-roll unlocked days')
    getPlanOptions.mockResolvedValueOnce({ options: [option('a')], considered: 1 })
    await click(button('Swap', dayEl(2)))
    expect(dayEl(2).querySelector('[data-testid="swap-picker"]')).not.toBeNull()

    await click(button('Done editing', page))

    expect(controlsIn(page)).toEqual([])
    expect(dayEl(2).querySelector('[data-testid="swap-picker"]')).toBeNull()
    expect(page.querySelector('[data-testid="plan-status"]')?.textContent).toContain('confirmed')
  })

  it('editing a confirmed day keeps the plan confirmed and raises the pending banner, sending nothing', async () => {
    const { page } = await confirmedPlan()
    expect(page.querySelector('[data-testid="pending-changes"]')).toBeNull()

    await click(button('Edit plan', page))
    await swapDayTwo()

    expect(page.querySelector('[data-testid="plan-status"]')?.textContent).toContain('confirmed')
    expect(page.querySelector('[data-testid="plan-status"]')?.textContent).not.toContain('draft')
    expect(page.querySelector('[data-testid="pending-changes"]')?.textContent).toContain(
      'changed since the Grocery list was last updated',
    )
    expect(putPlanGroceryList).not.toHaveBeenCalled()
    // Leaving edit mode re-settles the view; the change stays pending.
    await click(button('Done editing', page))
    expect(controlsIn(page)).toEqual([])
    expect(page.querySelector('[data-testid="pending-changes"]')).not.toBeNull()
  })

  it('updating the Grocery list sends the plan under the same plan id, exactly as the automatic update did', async () => {
    const { page, planId } = await confirmedPlan()
    await click(button('Edit plan', page))
    await swapDayTwo()

    await click(button('Update the Grocery list', page))

    expect(putPlanGroceryList).toHaveBeenCalledTimes(1)
    expect(putPlanGroceryList.mock.calls[0]?.[0].plan_id).toBe(planId)
    expect(putPlanGroceryList.mock.calls[0]?.[0].recipes).toContain('Recipe a')
    expect(page.querySelector('[data-testid="pending-changes"]')).toBeNull()
    expect(page.querySelector('[data-testid="plan-status"]')?.textContent).toContain('confirmed')
  })

  it('accepting the banner names what the update did to the list', async () => {
    const { page } = await confirmedPlan()
    await click(button('Edit plan', page))
    await swapDayTwo()
    putPlanGroceryList.mockImplementationOnce((body: { plan_id: string }) =>
      Promise.resolve({
        id: 1,
        status: 'active',
        created_at: '2026-12-15T10:00:00',
        sections: [],
        plan: { ...body },
        reconcile: {
          removed: ['fig', 'kiwi'],
          kept_bought: ['pear'],
          in_pantry: [],
          added: ['leek'],
        },
      }),
    )

    await click(button('Update the Grocery list', page))

    const line = page.querySelector('[data-testid="reconcile-summary"]')?.textContent ?? ''
    expect(line).toContain(
      '2 items nobody had bought and the plan no longer needs were removed (fig, kiwi)',
    )
    expect(line).toContain('1 item you had ticked as bought is kept')
    expect(line).toContain('1 item newly needed was added')
  })

  it('a change that does not alter the shopping list (a lock) raises no banner', async () => {
    const { page } = await confirmedPlan()
    await click(button('Edit plan', page))

    await click(button('Lock', dayEl(1)))

    expect(page.querySelector('[data-testid="pending-changes"]')).toBeNull()
  })

  it('"Start a new plan" is there in a draft, a confirmed plan and while editing', async () => {
    const page = await draft()
    expect(button('Start a new plan', page)).toBeDefined()

    await click(button('Confirm this plan', page))
    expect(button('Start a new plan', page)).toBeDefined()

    await click(button('Edit plan', page))
    expect(button('Start a new plan', page)).toBeDefined()
  })

  it('a confirmed plan survives a reload and still reads as confirmed and settled', async () => {
    const { page } = await confirmedPlan()
    await click(button('Edit plan', page))
    await swapDayTwo()
    expect(page.querySelector('[data-testid="pending-changes"]')).not.toBeNull()
    act(() => root?.unmount())
    host?.remove()
    createMealPlan.mockResolvedValue(FIRST) // the reload re-checks the plan against the pantry as it is now

    const reloaded = await mount()

    expect(reloaded.querySelector('[data-testid="plan-status"]')?.textContent).toContain(
      'confirmed',
    )
    expect(controlsIn(reloaded)).toEqual([])
    expect(button('Edit plan', reloaded)).toBeDefined()
    // The change that had not been sent is still waiting to be.
    expect(reloaded.querySelector('[data-testid="pending-changes"]')).not.toBeNull()
  })

  it('a plan confirmed before the banner existed is read as in step, with no banner', async () => {
    const { page } = await confirmedPlan()
    const stored = JSON.parse(localStorage.getItem(ACTIVE_PLAN_STORAGE_KEY) ?? '{}')
    delete stored.confirmed.syncedHash
    localStorage.setItem(ACTIVE_PLAN_STORAGE_KEY, JSON.stringify(stored))
    act(() => root?.unmount())
    host?.remove()
    void page
    createMealPlan.mockResolvedValue(FIRST)

    const reloaded = await mount()

    expect(reloaded.querySelector('[data-testid="pending-changes"]')).toBeNull()
  })

  it('a new plan beside a confirmed one is a draft; the confirmed one is kept and can be returned to', async () => {
    NOTHING_ON_THE_LIST()
    const page = await draft()
    await click(button('Confirm this plan', page))

    createMealPlan.mockResolvedValueOnce(planOf([day(0, 'n0'), day(1, 'n1')]))
    await click(button('Start a new plan', page))
    await click(button('Generate the new plan', page))

    expect(page.querySelector('[data-testid="plan-status"]')?.textContent).toContain('draft')
    expect(page.querySelector('[data-testid="other-active"]')?.textContent).toContain(
      'Your confirmed plan (Tue Dec 15 to Sat Dec 19, 5 days) is still active',
    )
    expect(localStorage.getItem(ACTIVE_PLAN_STORAGE_KEY)).not.toBeNull()

    await click(button('Back to the confirmed plan', page))
    expect(page.querySelector('[data-testid="plan-status"]')?.textContent).toContain('confirmed')
    expect(dayEl(0).textContent).toContain('Recipe r0')
  })

  it('a confirmed plan whose last day has passed is past: viewable, not deleted, not editable', async () => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(new Date('2026-12-30T12:00:00Z'))
    createMealPlan.mockResolvedValue(FIRST)
    try {
      localStorage.setItem(
        ACTIVE_PLAN_STORAGE_KEY,
        JSON.stringify({
          version: 1,
          savedAt: '',
          settings: {
            days: '5',
            servings: '2',
            startDate: '2026-12-15',
            restrictions: [],
            avoidText: '',
            dislikes: [],
            maxCookTime: '',
          },
          plan: FIRST,
          locks: [],
          cooked: {},
          checked: [],
          confirmed: { planId: 'p1', confirmedAt: '2026-12-14T10:00:00Z' },
        }),
      )
      getGroceryList.mockResolvedValue(
        withGrocery({
          plan: {
            plan_id: 'p1',
            start_date: '2026-12-15',
            end_date: '2026-12-19',
            day_count: 5,
            recipes: [],
          },
        }),
      )
      const page = await mount()

      expect(page.querySelector('[data-testid="plan-status"]')?.textContent).toContain('past')
      expect(page.querySelector('[data-testid="plan-status"]')?.textContent).toContain(
        'stays on the Grocery page until you confirm another plan',
      )
      expect(dayEl(0).textContent).toContain('Recipe r0')
      // Past is settled for good: no per-day controls and no way into edit mode.
      expect(button('Swap', dayEl(0))).toBeUndefined()
      expect(button('Edit plan', page)).toBeUndefined()
      expect(putPlanGroceryList).not.toHaveBeenCalled()
    } finally {
      vi.useRealTimers()
    }
  })
})

describe('one path: nothing derived from the recipes is left describing the old plan', () => {
  const needsShopping = (indices: number[]): MealPlanResult['days'] =>
    FIRST.days.map((d) =>
      indices.includes(d.day_index)
        ? ({ ...d, can_cook: false } as MealPlanResult['days'][number])
        : d,
    )

  it('the "plan only the days I can cook" option follows the days on screen, not a stored count', async () => {
    createMealPlan.mockResolvedValueOnce(
      planOf(needsShopping([4]), {
        readiness: { planned_days: 5, cookable_days: 4, needs_shopping_days: [4] },
      }),
    )
    const page = await mount()
    await click(button('Generate plan', page))
    expect(page.querySelector('[data-testid="shopping-note"]')?.textContent).toContain(
      '4 of 5 days',
    )

    // Plan only the days I can cook: the shopping day goes off and the option goes with it.
    createMealPlan.mockResolvedValueOnce(
      planOf(
        FIRST.days.map((d) =>
          d.day_index === 4
            ? ({ state: 'off', day_index: 4, date: d.date, locked: false } as const)
            : d,
        ),
        { readiness: { planned_days: 4, cookable_days: 4, needs_shopping_days: [] } },
      ),
    )
    await click(button('Plan only the 4 days I can cook', page))
    expect(page.querySelector('[data-testid="shopping-note"]')).toBeNull()

    // Add a meal back into that slot, and it is a day that needs shopping: the option is back.
    createMealPlan.mockResolvedValueOnce(
      planOf(needsShopping([4]), {
        readiness: { planned_days: 5, cookable_days: 4, needs_shopping_days: [4] },
      }),
    )
    await click(button('Add a meal back', page))
    expect(page.querySelector('[data-testid="shopping-note"]')?.textContent).toContain(
      '4 of 5 days',
    )
    expect(button('Plan only the 4 days I can cook', page)).toBeDefined()
  })

  it('does not trust a readiness block that disagrees with the days (a stored or stale one)', async () => {
    // The block says everything is cookable; one day on screen is not.
    createMealPlan.mockResolvedValueOnce(
      planOf(needsShopping([2]), {
        readiness: { planned_days: 5, cookable_days: 5, needs_shopping_days: [] },
      }),
    )
    const page = await mount()
    await click(button('Generate plan', page))
    expect(page.querySelector('[data-testid="shopping-note"]')?.textContent).toContain(
      '4 of 5 days',
    )
  })

  it('cooking a day updates how many days the pantry can cook, before the server has answered', async () => {
    createMealPlan.mockResolvedValueOnce(
      planOf(needsShopping([3]), {
        readiness: { planned_days: 5, cookable_days: 4, needs_shopping_days: [3] },
      }),
    )
    const page = await mount()
    await click(button('Generate plan', page))
    expect(page.querySelector('[data-testid="shopping-note"]')?.textContent).toContain(
      '4 of 5 days',
    )

    let release: (plan: MealPlanResult) => void = () => undefined
    createMealPlan.mockReturnValueOnce(
      new Promise<MealPlanResult>((resolve) => (release = resolve)),
    )
    await click(button('Cook', dayEl(0)))
    await click(button('Cook This', dayEl(0)))

    // Day 0 is cooked and the answer has not arrived: the note already counts four planned days, not five.
    expect(page.querySelector('[data-testid="shopping-note"]')?.textContent).toContain(
      '3 of 4 days',
    )
    await act(async () =>
      release(
        planOf(
          needsShopping([3]).map((d) =>
            d.day_index === 0 ? { ...d, state: 'done' } : d,
          ) as MealPlanResult['days'],
        ),
      ),
    )
  })
})

describe('a day keeps what it was planned for', () => {
  // The fixture plan is dated Dec 15-19 2026: pin the clock so it is not "over" whenever this suite runs.
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(new Date('2026-12-16T12:00:00Z'))
  })
  afterEach(() => vi.useRealTimers())

  async function typeInto(label: string, value: string): Promise<void> {
    const input = document.querySelector(`[aria-label="${label}"]`) as HTMLInputElement
    const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set
    await act(async () => {
      set?.call(input, value)
      input.dispatchEvent(new Event('input', { bubbles: true }))
    })
  }
  const dateField = (): HTMLInputElement =>
    document.querySelector('[aria-label="Start date"]') as HTMLInputElement

  async function withPlan(plan: MealPlanResult = FIRST): Promise<HTMLElement> {
    createMealPlan.mockResolvedValueOnce(plan)
    const page = await mount()
    await click(button('Generate plan', page))
    return page
  }

  it('a locked day keeps its servings when the form is set to another number, and the rest take the new one', async () => {
    const page = await withPlan()
    await click(button('Lock', dayEl(1)))
    await typeInto('Servings', '4')
    createMealPlan.mockResolvedValueOnce(
      planOf([day(0, 'x0'), day(1), day(2, 'x2'), day(3, 'x3'), day(4, 'x4')]),
    )

    await click(button('Re-roll unlocked days', page))

    const req = lastRequest()
    expect(req.servings).toBe(4) // the default for days that are re-chosen
    expect(req.day_specs?.[1]).toMatchObject({ state: 'locked', recipe_id: 'r1', servings: 2 })
    expect(req.day_specs?.[0]).toEqual({ state: 'open' }) // nothing fixed, so it takes the default
  })

  it('every kept day carries its own servings, so a swap or a cook cannot change them either', async () => {
    const page = await withPlan()
    await typeInto('Servings', '6')
    createMealPlan.mockResolvedValueOnce(FIRST)

    await click(button('Remove', dayEl(3)))

    const specs = lastRequest().day_specs ?? []
    expect(specs.filter((s) => s.state === 'locked').map((s) => s.servings)).toEqual([2, 2, 2, 2])
    expect(page.textContent).toContain('Servings is the default for days you re-roll')
  })

  const daysField = (): HTMLInputElement =>
    document.querySelector('[aria-label="Days"]') as HTMLInputElement

  it('Days and the start date are closed while a plan exists, say why, and point at "Start a new plan"', async () => {
    const page = await withPlan()

    expect(dateField().disabled).toBe(true)
    expect(dateField().value).toBe('2026-12-15') // the plan's date, not whatever the form held
    expect(daysField().disabled).toBe(true)
    expect(daysField().value).toBe('5') // the plan's length
    const note = page.querySelector('[data-testid="start-date-note"]')?.textContent ?? ''
    expect(note).toContain('belong to this plan')
    expect(note).toContain('Start a new plan')
    expect(note).toContain('Remove on that day')
    createMealPlan.mockResolvedValueOnce(FIRST)
    await click(button('Re-roll unlocked days', page))
    expect(lastRequest().start_date).toBe('2026-12-15')
    expect(lastRequest().days).toBe(5)
  })

  it('there is one button for a new plan: it opens the fields, and a second press generates', async () => {
    const page = await withPlan()
    expect(button('Plan for a different start date', page)).toBeUndefined() // no second button for one field

    createMealPlan.mockClear()
    await click(button('Start a new plan', page))
    expect(createMealPlan).not.toHaveBeenCalled() // the first press only opens the flow
    expect(dateField().disabled).toBe(false)
    expect(daysField().disabled).toBe(false)
    expect(page.querySelector('[data-testid="start-date-note"]')?.textContent).toContain(
      'for the new plan only',
    )
    await typeInto('Start date', '2027-01-10')
    await typeInto('Days', '3')
    createMealPlan.mockResolvedValueOnce(
      planOf([day(0), day(1), day(2)], { start_date: '2027-01-10' }),
    )

    await click(button('Generate the new plan', page))

    expect(lastRequest().start_date).toBe('2027-01-10')
    expect(lastRequest().days).toBe(3)
    expect(dateField().disabled).toBe(true) // closed again once the new plan exists
    expect(daysField().value).toBe('3')
  })

  it('what is typed while making a new plan does not touch the plan being kept', async () => {
    const page = await withPlan()
    await click(button('Start a new plan', page))
    await typeInto('Start date', '2027-01-10')
    await typeInto('Days', '3')
    createMealPlan.mockResolvedValueOnce(FIRST)

    await click(button('Re-roll unlocked days', page))

    expect(lastRequest().start_date).toBe('2026-12-15')
    expect(lastRequest().days).toBe(5)
  })

  it('"Keep this plan" backs out and the fields close on the plan’s own values', async () => {
    const page = await withPlan()
    await click(button('Start a new plan', page))
    await typeInto('Days', '3')

    await click(button('Keep this plan', page))

    expect(daysField().disabled).toBe(true)
    expect(daysField().value).toBe('5')
    expect(dateField().value).toBe('2026-12-15')
    expect(button('Generate the new plan', page)).toBeUndefined()
    // What was typed is not kept in the saved form either.
    const saved = JSON.parse(localStorage.getItem(PLAN_STORAGE_KEY) as string)
    expect(saved.settings.days).toBe('5')
    expect(saved.settings.startDate).toBe('2026-12-15')
  })

  function keepStoredPlan(settingsDate: string): void {
    localStorage.setItem(
      PLAN_STORAGE_KEY,
      JSON.stringify({
        version: 1,
        savedAt: '2026-12-15T00:00:00Z',
        settings: {
          days: '5',
          startDate: settingsDate,
          servings: '2',
          maxCookTime: '',
          restrictions: [],
          avoidText: '',
          dislikes: [],
        },
        plan: FIRST,
        locks: [],
        cooked: {},
        checked: [],
      }),
    )
  }

  it('a plan saved with a drifted form still shows, and starts a new plan from, the plan’s own days and date', async () => {
    vi.setSystemTime(new Date('2026-12-14T12:00:00Z')) // the plan has not started: its date is still the next one
    keepStoredPlan('2027-03-01') // a plan saved by an older version, whose form date had drifted
    const stored = JSON.parse(localStorage.getItem(PLAN_STORAGE_KEY) as string)
    stored.settings.days = '9'
    localStorage.setItem(PLAN_STORAGE_KEY, JSON.stringify(stored))
    createMealPlan.mockResolvedValue(FIRST)
    const page = await mount()
    expect(dateField().value).toBe('2026-12-15')
    expect(daysField().value).toBe('5')
    createMealPlan.mockClear()
    createMealPlan.mockResolvedValueOnce(FIRST)

    await click(button('Start a new plan', page))
    await click(button('Generate the new plan', page))

    expect(lastRequest().start_date).toBe('2026-12-15')
    expect(lastRequest().days).toBe(5)
  })

  it('relaxing a partial plan, with the fields closed, makes the new plan from the plan’s own days and date', async () => {
    const partial = planOf(
      [
        day(0),
        day(1),
        { state: 'unfilled', day_index: 2, date: '2026-12-17', locked: false, reason: 'None fit.' },
      ],
      {
        plan_status: 'partial',
        unfilled_days: [{ day_index: 2, date: '2026-12-17' }],
        relaxations: [
          {
            change: 'Allow recipes of any cooking time',
            kind: 'max_cook_time',
            value: null,
            fills_days: 1,
            of_days: 1,
          },
        ],
      },
    )
    localStorage.setItem(
      PLAN_STORAGE_KEY,
      JSON.stringify({
        version: 1,
        savedAt: '2026-12-15T00:00:00Z',
        settings: {
          days: '9', // a form that drifted
          startDate: '2027-03-01',
          servings: '2',
          maxCookTime: '20',
          restrictions: [],
          avoidText: '',
          dislikes: [],
        },
        plan: partial,
        locks: [],
        cooked: {},
        checked: [],
      }),
    )
    createMealPlan.mockResolvedValue(partial)
    const page = await mount()
    createMealPlan.mockClear()
    createMealPlan.mockResolvedValueOnce(planOf([day(0), day(1), day(2)]))

    await click(button('Allow recipes of any cooking time', page))

    expect(lastRequest().days).toBe(3)
    expect(lastRequest().start_date).toBe('2026-12-15')
    expect(lastRequest().max_cook_time_minutes).toBeUndefined()
  })

  it('a plan that is over opens its fields, and one press of "Start a new plan" makes the next plan', async () => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(new Date('2027-01-30T12:00:00Z'))
    try {
      keepStoredPlan('2026-12-15')
      createMealPlan.mockResolvedValue(FIRST)
      const page = await mount()

      expect(dateField().disabled).toBe(false)
      expect(daysField().disabled).toBe(false)
      expect(dateField().value >= '2027-01-30').toBe(true) // not a day that has gone by
      createMealPlan.mockClear()
      createMealPlan.mockResolvedValueOnce(FIRST)
      await click(button('Start a new plan', page))
      expect(createMealPlan).toHaveBeenCalledTimes(1) // nothing to open: the fields were already open
    } finally {
      vi.useRealTimers()
    }
  })

  it('no longer says that changed settings apply to later swaps in general', async () => {
    const page = await withPlan()

    expect(page.textContent).toContain('The start date belongs to the plan.')
    expect(page.textContent).toContain(
      'Restrictions and time limits apply to days you haven’t locked',
    )
    expect(page.textContent).not.toContain('Changed settings apply to later swaps too')
  })

  it('a cooked day shows, and is re-checked with, the servings the history recorded', async () => {
    postCook.mockResolvedValue({ ...COOKED, meal: { ...COOKED.meal, servings_made: 5 } })
    await withPlan()
    let release: (plan: MealPlanResult) => void = () => undefined
    createMealPlan.mockReturnValueOnce(
      new Promise<MealPlanResult>((resolve) => (release = resolve)),
    )

    await click(button('Cook', dayEl(1)))
    await click(button('Cook This', dayEl(1)))

    // Before the server answers the day already reads what was recorded, not the plan's 2.
    expect(dayEl(1).textContent).toContain('5 servings')
    expect(lastRequest().day_specs?.[1]).toMatchObject({ state: 'done', servings: 5 })
    await act(async () => release(afterCook({})))
  })

  it('a plan stored before days carried their own figure still works: servings are worked back from the cook', async () => {
    const old = planOf([
      day(0, 'r0', { servings: 4, leftover_days: ['2026-12-16'] }), // cooks 2 portions plus one leftover day
      {
        state: 'leftover',
        day_index: 1,
        date: '2026-12-16',
        locked: false,
        source_index: 0,
      } as never,
      day(2),
    ])
    localStorage.setItem(
      PLAN_STORAGE_KEY,
      JSON.stringify({
        version: 1,
        savedAt: '2026-12-15T00:00:00Z',
        settings: {
          days: '3',
          startDate: '2027-03-01', // the form was changed after: neither it nor the 9 may leak into the plan
          servings: '9',
          maxCookTime: '',
          restrictions: [],
          avoidText: '',
          dislikes: [],
        },
        plan: old,
        locks: [],
        cooked: {},
        checked: [],
      }),
    )
    createMealPlan.mockResolvedValue(old)

    await mount()

    const specs = lastRequest().day_specs ?? []
    expect(specs[0]).toMatchObject({ state: 'locked', recipe_id: 'r0', servings: 2 })
    expect(specs[2]).toMatchObject({ state: 'locked', recipe_id: 'r2', servings: 2 })
    expect(lastRequest().start_date).toBe('2026-12-15')
  })
})

describe('"Plan only the days I can cook" and locked days', () => {
  const SHOPPING = planOf([
    day(0),
    day(1, 'r1', { can_cook: false, missing_ingredient_names: ['cabbage'] }),
    day(2),
    day(3, 'r3', { can_cook: false, missing_ingredient_names: ['rice'] }),
    day(4),
  ])

  async function withLockedShoppingDay(): Promise<HTMLElement> {
    createMealPlan.mockResolvedValueOnce(SHOPPING)
    const page = await mount()
    await click(button('Generate plan', page))
    await click(button('Lock', dayEl(1)))
    return page
  }

  it('asks before it takes a locked day off, naming the day and what it needs, and sends nothing yet', async () => {
    const page = await withLockedShoppingDay()
    createMealPlan.mockClear()

    await click(button('Plan only the 3 days I can cook', page))

    expect(page.querySelector('[data-testid="locked-shopping-confirm"]')?.textContent).toContain(
      'Wed Dec 16 is locked and needs cabbage. Keep it, or take it off too?',
    )
    expect(createMealPlan).not.toHaveBeenCalled()
  })

  it('Keep it holds the lock and still takes the unlocked shopping day off', async () => {
    const page = await withLockedShoppingDay()
    await click(button('Plan only the 3 days I can cook', page))
    createMealPlan.mockResolvedValueOnce(
      planOf([
        day(0),
        day(1, 'r1', { can_cook: false, missing_ingredient_names: ['cabbage'] }),
        day(2),
        { state: 'off', day_index: 3, date: '2026-12-18', locked: false },
        day(4),
      ]),
    )

    await click(button('Keep it (4 days)', page))

    expect(lastRequest().day_specs?.map((s) => s.state)).toEqual([
      'locked',
      'locked',
      'locked',
      'off',
      'locked',
    ])
    expect(dayEl(1).textContent).toContain('locked')
    expect(page.querySelector('[data-testid="locked-shopping-confirm"]')).toBeNull()
  })

  it('Take it off too drops the lock, because the user said so', async () => {
    const page = await withLockedShoppingDay()
    await click(button('Plan only the 3 days I can cook', page))
    createMealPlan.mockResolvedValueOnce(
      planOf([
        day(0),
        { state: 'off', day_index: 1, date: '2026-12-16', locked: false },
        day(2),
        { state: 'off', day_index: 3, date: '2026-12-18', locked: false },
        day(4),
      ]),
    )

    await click(button('Take it off too (3 days)', page))

    expect(lastRequest().day_specs?.map((s) => s.state)).toEqual([
      'locked',
      'off',
      'locked',
      'off',
      'locked',
    ])
    expect(page.textContent).toContain('0 locked')
  })

  it('with no locked day among the shopping days it goes straight ahead, as before', async () => {
    createMealPlan.mockResolvedValueOnce(SHOPPING)
    const page = await mount()
    await click(button('Generate plan', page))
    createMealPlan.mockResolvedValueOnce(planOf([day(0), day(2), day(4)]))

    await click(button('Plan only the 3 days I can cook', page))

    expect(page.querySelector('[data-testid="locked-shopping-confirm"]')).toBeNull()
    expect(lastRequest().day_specs?.map((s) => s.state)).toEqual([
      'locked',
      'off',
      'locked',
      'off',
      'locked',
    ])
  })
})

describe('a re-roll never hands back what it already showed', () => {
  // The fixture plan is dated Dec 15-19 2026: pin the clock so it is not "over" whenever this suite runs.
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(new Date('2026-12-16T12:00:00Z'))
  })
  afterEach(() => vi.useRealTimers())

  const unsatisfiable = (): ApiError =>
    new ApiError(422, {
      code: 'plan_unsatisfiable',
      message: 'nothing fits',
      trace_id: null,
      day_index: 0,
      relaxations: [],
    })
  /** A five-day plan whose recipes are `<prefix>0` to `<prefix>4`. */
  const set = (prefix: string, keep: Record<number, string> = {}): MealPlanResult =>
    planOf([0, 1, 2, 3, 4].map((i) => day(i, keep[i] ?? `${prefix}${i}`)))
  const excluded = (call: number): string[] =>
    (createMealPlan.mock.calls[call]?.[0] as MealPlanRequest).exclude_recipe_ids ?? []
  const stored = (): { rolledPast?: string[] } =>
    JSON.parse(localStorage.getItem(PLAN_STORAGE_KEY) ?? '{}')

  async function withPlan(): Promise<HTMLElement> {
    createMealPlan.mockResolvedValueOnce(FIRST) // r0 .. r4
    const page = await mount()
    await click(button('Generate plan', page))
    createMealPlan.mockClear()
    return page
  }
  const reroll = (page: HTMLElement): Promise<void> => click(button('Re-roll unlocked days', page))

  it('every later re-roll excludes everything the earlier ones showed, so no plan comes back', async () => {
    const page = await withPlan()
    createMealPlan.mockResolvedValueOnce(set('a'))
    await reroll(page)
    createMealPlan.mockResolvedValueOnce(set('b'))
    await reroll(page)
    createMealPlan.mockResolvedValueOnce(set('c'))
    await reroll(page)

    expect(new Set(excluded(0))).toEqual(new Set(['r0', 'r1', 'r2', 'r3', 'r4']))
    expect(new Set(excluded(1))).toEqual(
      new Set(['r0', 'r1', 'r2', 'r3', 'r4', 'a0', 'a1', 'a2', 'a3', 'a4']),
    )
    expect(excluded(2)).toEqual(expect.arrayContaining(['r0', 'a0', 'b0', 'b4']))
    expect(excluded(2)).toHaveLength(15)
  })

  it('locked days are never touched and never excluded, across every re-roll', async () => {
    const page = await withPlan()
    await click(button('Lock', dayEl(1)))
    createMealPlan.mockResolvedValueOnce(set('a', { 1: 'r1' }))
    await reroll(page)
    createMealPlan.mockResolvedValueOnce(set('b', { 1: 'r1' }))
    await reroll(page)

    for (const call of [0, 1]) {
      const specs = (createMealPlan.mock.calls[call]?.[0] as MealPlanRequest).day_specs
      expect(specs?.[1]).toMatchObject({ state: 'locked', recipe_id: 'r1' })
      expect(excluded(call)).not.toContain('r1')
    }
    expect(dayEl(1).textContent).toContain('Recipe r1')
    expect(dayEl(1).textContent).toContain('locked')
  })

  it('a re-roll that fails adds nothing to what is remembered', async () => {
    const page = await withPlan()
    createMealPlan.mockRejectedValueOnce(unsatisfiable())
    await reroll(page)

    expect(createMealPlan).toHaveBeenCalledTimes(1) // nothing was remembered, so nothing to start again
    expect(page.textContent).toContain('No other combination fits')
    expect(stored().rolledPast ?? []).toEqual([])
    expect(page.querySelector('[data-testid="reroll-restarted"]')).toBeNull()
  })

  it('when every unseen recipe is gone it tries once more, starts the memory again, and says so', async () => {
    const page = await withPlan()
    createMealPlan.mockResolvedValueOnce(set('a'))
    await reroll(page)
    createMealPlan.mockClear()
    createMealPlan.mockRejectedValueOnce(unsatisfiable())
    createMealPlan.mockResolvedValueOnce(set('b'))

    await reroll(page)

    expect(createMealPlan).toHaveBeenCalledTimes(2)
    expect(excluded(0)).toHaveLength(10) // everything seen so far
    expect(new Set(excluded(1))).toEqual(new Set(['a0', 'a1', 'a2', 'a3', 'a4'])) // only what is replaced
    expect(page.querySelector('[data-testid="reroll-restarted"]')?.textContent).toContain(
      'every recipe that fits these days',
    )
    expect(page.querySelector('[data-testid="reroll-restarted"]')?.textContent).toContain(
      'some may repeat',
    )
    expect(new Set(stored().rolledPast)).toEqual(new Set(['a0', 'a1', 'a2', 'a3', 'a4']))

    createMealPlan.mockResolvedValueOnce(set('c'))
    await reroll(page)
    expect(page.querySelector('[data-testid="reroll-restarted"]')).toBeNull() // said once, until the next action
  })

  it('a plan that is over-tight even with nothing remembered keeps the old message and the old memory', async () => {
    const page = await withPlan()
    createMealPlan.mockResolvedValueOnce(set('a'))
    await reroll(page)
    createMealPlan.mockClear()
    createMealPlan.mockRejectedValue(unsatisfiable()) // the retry fails too

    await reroll(page)

    expect(createMealPlan).toHaveBeenCalledTimes(2)
    expect(page.textContent).toContain('No other combination fits')
    expect(page.querySelector('[data-testid="reroll-restarted"]')).toBeNull()
    expect(new Set(stored().rolledPast)).toEqual(new Set(['r0', 'r1', 'r2', 'r3', 'r4'])) // unchanged
    expect(dayEl(0).textContent).toContain('Recipe a0') // and the plan is as it was
  })

  it('what is remembered survives a reload, and a new plan starts with none', async () => {
    const page = await withPlan()
    createMealPlan.mockResolvedValueOnce(set('a'))
    await reroll(page)
    expect(new Set(stored().rolledPast)).toEqual(new Set(['r0', 'r1', 'r2', 'r3', 'r4']))
    act(() => root?.unmount())
    host?.remove()
    createMealPlan.mockResolvedValue(set('a')) // the check on the way back
    const again = await mount()
    createMealPlan.mockClear()
    createMealPlan.mockResolvedValueOnce(set('b'))

    await reroll(again)

    expect(new Set(excluded(0))).toEqual(
      new Set(['r0', 'r1', 'r2', 'r3', 'r4', 'a0', 'a1', 'a2', 'a3', 'a4']),
    )

    await click(button('Start a new plan', again))
    createMealPlan.mockResolvedValueOnce(set('n'))
    await click(button('Generate the new plan', again))
    expect(stored().rolledPast).toEqual([])
  })

  it('a plan stored before the memory existed loads with none', async () => {
    const old = JSON.parse(
      JSON.stringify({ version: 1, savedAt: '', settings: {}, plan: FIRST, locks: [] }),
    )
    expect(old.rolledPast).toBeUndefined()
    createMealPlan.mockResolvedValueOnce(FIRST)
    const page = await mount()
    await click(button('Generate plan', page))
    localStorage.setItem(
      PLAN_STORAGE_KEY,
      JSON.stringify({
        ...JSON.parse(localStorage.getItem(PLAN_STORAGE_KEY) as string),
        rolledPast: undefined,
      }),
    )
    act(() => root?.unmount())
    host?.remove()
    createMealPlan.mockResolvedValue(FIRST)
    const again = await mount()
    createMealPlan.mockClear()
    createMealPlan.mockResolvedValueOnce(set('a'))

    await reroll(again)

    expect(new Set(excluded(0))).toEqual(new Set(['r0', 'r1', 'r2', 'r3', 'r4']))
  })
})

describe('the re-roll button says why it cannot do anything', () => {
  const left = (i: number, source: number): MealPlanResult['days'][number] =>
    ({
      state: 'leftover',
      day_index: i,
      date: `2026-12-${15 + i}`,
      locked: false,
      source_index: source,
      source_date: `2026-12-${15 + source}`,
      recipe_id: `r${source}`,
      recipe_name: `Recipe r${source}`,
      cuisine: null,
      servings: 2,
    }) as MealPlanResult['days'][number]
  const off = (i: number): MealPlanResult['days'][number] => ({
    state: 'off',
    day_index: i,
    date: `2026-12-${15 + i}`,
    locked: false,
  })
  const rerollButton = (): HTMLButtonElement => button('Re-roll unlocked days') as HTMLButtonElement
  const hint = (): HTMLElement =>
    document.querySelector('[data-testid="reroll-hint"]') as HTMLElement

  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(new Date('2026-12-16T12:00:00Z'))
  })
  afterEach(() => vi.useRealTimers())

  async function show(plan: MealPlanResult): Promise<HTMLElement> {
    createMealPlan.mockResolvedValueOnce(plan)
    const page = await mount()
    await click(button('Generate plan', page))
    return page
  }

  it('says what it will do when there is something to re-roll, and is described by that line', async () => {
    await show(FIRST)
    await click(button('Lock', dayEl(1)))

    expect(rerollButton().disabled).toBe(false)
    expect(hint().textContent).toContain('1 locked, 4 to re-roll')
    expect(hint().textContent).not.toContain('Nothing to re-roll')
    expect(rerollButton().getAttribute('aria-describedby')).toBe(hint().id)
  })

  it('every day locked: disabled, with the reason', async () => {
    await show(planOf([day(0), day(1), day(2)]))
    for (const i of [0, 1, 2]) await click(button('Lock', dayEl(i)))

    expect(rerollButton().disabled).toBe(true)
    expect(hint().textContent).toContain('3 locked, 0 to re-roll')
    expect(hint().textContent).toContain(
      'Nothing to re-roll: every cooking day is locked. Unlock a day',
    )
    expect(rerollButton().getAttribute('aria-describedby')).toBe(hint().id)
  })

  it('the only unlocked day is held by its leftover day: disabled, and the line says so', async () => {
    await show(planOf([day(0, 'r0', { leftover_days: ['2026-12-16'] }), left(1, 0), day(2)]))
    await click(button('Lock', dayEl(2)))

    expect(rerollButton().disabled).toBe(true)
    expect(hint().textContent).toContain('1 locked, 0 to re-roll, 1 held with its leftover day')
    expect(hint().textContent).toContain('locked or has leftovers')
    expect(hint().textContent).toContain('remove its leftover day')
  })

  it('every cook day held by leftovers, none locked: its own reason', async () => {
    await show(planOf([day(0, 'r0', { leftover_days: ['2026-12-16'] }), left(1, 0)]))

    expect(rerollButton().disabled).toBe(true)
    expect(hint().textContent).toContain('every cooking day has leftovers')
  })

  it('no cooking day at all: its own reason', async () => {
    await show(planOf([off(0), off(1)]))

    expect(rerollButton().disabled).toBe(true)
    expect(hint().textContent).toContain('there is no cooking day left to re-roll')
  })

  it('a held day is counted apart from the days that will change, and the rest still re-roll', async () => {
    await show(
      planOf([day(0, 'r0', { leftover_days: ['2026-12-16'] }), left(1, 0), day(2), day(3)]),
    )

    expect(rerollButton().disabled).toBe(false)
    expect(hint().textContent).toContain('0 locked, 2 to re-roll, 1 held with its leftover day')
  })
})

describe('leftovers: moving one, adding another, and saying why there is nothing to choose', () => {
  // The fixture plan is dated Dec 15-19 2026: pin the clock so it is not "over" whenever this suite runs.
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(new Date('2026-12-16T12:00:00Z'))
  })
  afterEach(() => vi.useRealTimers())

  const offer = (i: number, replaces: string | null = `Recipe r${i}`) => ({
    day_index: i,
    date: `2026-12-${15 + i}`,
    replaces,
  })
  const leftoverDay = (i: number, source: number, move: ReturnType<typeof offer>[]) =>
    ({
      state: 'leftover',
      day_index: i,
      date: `2026-12-${15 + i}`,
      locked: false,
      source_index: source,
      source_date: `2026-12-${15 + source}`,
      recipe_id: `r${source}`,
      recipe_name: `Recipe r${source}`,
      cuisine: null,
      servings: 2,
      move_options: move,
      move_reason: null,
    }) as MealPlanResult['days'][number]
  async function show(plan: MealPlanResult): Promise<HTMLElement> {
    createMealPlan.mockResolvedValueOnce(plan)
    const page = await mount()
    await click(button('Generate plan', page))
    createMealPlan.mockClear()
    return page
  }
  const leftoverSpecsIn = (specs: PlanDaySpec[] | undefined): number[] =>
    (specs ?? []).flatMap((s, i) => (s.state === 'leftover' ? [i] : []))

  it('moving the leftovers leaves ONE leftover day, plans the old day again, and keeps the cook as it was', async () => {
    await show(
      planOf([
        day(0, 'r0', { servings: 4, portions: 2, leftover_days: ['2026-12-17'] }),
        day(1),
        leftoverDay(2, 0, [offer(1), offer(3, null)]),
        day(3),
      ]),
    )
    createMealPlan.mockResolvedValueOnce(FIRST)

    await click(button('Move these leftovers', dayEl(2)))
    await click(button('Eat leftovers', dayEl(2).querySelectorAll('li')[1] as HTMLElement)) // day 3: nothing planned

    const specs = lastRequest().day_specs
    expect(specs?.[2]).toEqual({ state: 'open' })
    expect(specs?.[3]).toEqual({ state: 'leftover', source_index: 0 })
    expect(leftoverSpecsIn(specs)).toEqual([3]) // one, not two
    expect(specs?.[0]).toMatchObject({ state: 'locked', recipe_id: 'r0', servings: 2 }) // its cook, unchanged
  })

  it('moving onto a day that already has a recipe asks first, and sends nothing until told to', async () => {
    await show(
      planOf([
        day(0, 'r0', { servings: 4, portions: 2, leftover_days: ['2026-12-17'] }),
        day(1),
        leftoverDay(2, 0, [offer(1)]),
        day(3),
      ]),
    )
    createMealPlan.mockResolvedValueOnce(FIRST)

    await click(button('Move these leftovers', dayEl(2)))
    await click(button('Eat leftovers', dayEl(2)))

    expect(createMealPlan).not.toHaveBeenCalled()
    expect(dayEl(2).querySelector('[data-testid="leftover-confirm"]')?.textContent).toContain(
      'Wed Dec 16 already has Recipe r1. Replace it with leftovers of Recipe r0?',
    )
    await click(button('Keep it', dayEl(2)))
    expect(createMealPlan).not.toHaveBeenCalled()
    await click(button('Eat leftovers', dayEl(2)))
    await click(button('Replace it', dayEl(2)))
    expect(leftoverSpecsIn(lastRequest().day_specs)).toEqual([1])
  })

  it('adding another leftover day is still there, under its own name, and adds', async () => {
    await show(
      planOf([
        day(0, 'r0', {
          servings: 4,
          portions: 2,
          leftover_days: ['2026-12-17'],
          leftover_options: [offer(3, null)],
        }),
        day(1),
        leftoverDay(2, 0, []),
        day(3),
      ]),
    )
    createMealPlan.mockResolvedValueOnce(FIRST)

    await click(button('Add another leftover day', dayEl(0)))
    await click(button('Eat leftovers', dayEl(0)))

    expect(leftoverSpecsIn(lastRequest().day_specs)).toEqual([2, 3]) // both: the cook now feeds three days
  })

  const BLOCKED = (): MealPlanResult =>
    planOf([
      day(0, 'r0', { leftover_options: [offer(1), offer(2), offer(3)] }),
      day(1),
      day(2),
      day(3),
    ])

  it('locking every day it could feed shows why the leftover button is gone, naming the days', async () => {
    await show(BLOCKED())
    expect(button('Cook once, eat twice', dayEl(0))).toBeDefined()

    for (const i of [1, 2, 3]) await click(button('Lock', dayEl(i)))

    expect(button('Cook once, eat twice', dayEl(0))).toBeUndefined()
    expect(dayEl(0).textContent).toContain(
      'Every day it could feed is locked (Wed Dec 16, Thu Dec 17, Fri Dec 18)',
    )
  })

  it('the reason follows the locks as they change, with no request and no reload', async () => {
    await show(BLOCKED())
    for (const i of [1, 2, 3]) await click(button('Lock', dayEl(i)))
    expect(dayEl(0).textContent).toContain('Every day it could feed is locked')

    await click(button('Unlock', dayEl(2)))

    expect(button('Cook once, eat twice', dayEl(0))).toBeDefined()
    expect(dayEl(0).textContent).not.toContain('Every day it could feed is locked')
    await click(button('Cook once, eat twice', dayEl(0)))
    expect(dayEl(0).querySelectorAll('[data-testid="leftover-picker"] li')).toHaveLength(1) // only day 2
    expect(createMealPlan).not.toHaveBeenCalled() // nothing was asked of the server
  })

  it('a leftover day whose possible moves are all locked says so', async () => {
    await show(
      planOf([
        day(0, 'r0', { leftover_days: ['2026-12-16'] }),
        leftoverDay(1, 0, [offer(2), offer(3)]),
        day(2),
        day(3),
      ]),
    )
    for (const i of [2, 3]) await click(button('Lock', dayEl(i)))

    expect(button('Move these leftovers', dayEl(1))).toBeUndefined()
    expect(dayEl(1).querySelector('[data-testid="move-reason"]')?.textContent).toContain(
      'Every day it could feed is locked',
    )
  })
})

describe('a cook that only replays an earlier one', () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(new Date('2026-12-16T12:00:00Z'))
  })
  afterEach(() => vi.useRealTimers())

  async function cookDay1(): Promise<HTMLElement> {
    createMealPlan.mockResolvedValueOnce(FIRST)
    const page = await mount()
    await click(button('Generate plan', page))
    createMealPlan.mockResolvedValueOnce(afterCook({}))
    await click(button('Cook', dayEl(1)))
    await click(button('Cook This', dayEl(1)))
    return page
  }

  it('reads as already cooked: no receipt, no claim that ingredients came off, and the rating history holds', async () => {
    getPantry.mockResolvedValue({
      items: [
        {
          id: 1,
          name: 'butter',
          display_name: 'Butter',
          quantity: 1,
          unit: 'container',
          category: 'dairy',
          package_amount: 500,
          package_unit: 'g',
          remaining_amount: 440,
          fullness: 0.88,
        },
      ],
      count: 1,
    })
    postCook.mockResolvedValue({
      ...COOKED,
      meal: { ...COOKED.meal, rating: 4 },
      deducted: [
        {
          name: 'Butter',
          before: 500,
          after: 475,
          quantity_removed: 25,
          quantity_requested: 25,
          short_by: 0,
          unit: 'g',
        },
      ],
      idempotent_replay: true,
    })

    await cookDay1()

    const card = dayEl(1)
    expect(card.querySelector('[data-testid="cooked-line"]')?.textContent).toContain(
      'Already cooked and logged earlier, rated 4/5. Nothing more was taken off your pantry',
    )
    expect(card.textContent).not.toContain('Its ingredients came off your pantry')
    expect(card.querySelector('[data-testid="plan-cook-receipt"]')).toBeNull()
    expect(card.textContent).not.toContain('Butter: 500')
    // What it shows instead is the pantry as it is now.
    expect(card.querySelector('[data-testid="pantry-now"]')?.textContent).toContain(
      'Butter: 440 g left of 500 g',
    )
    const stored = JSON.parse(localStorage.getItem(PLAN_STORAGE_KEY) ?? '{}')
    expect(stored.cooked['1']).toMatchObject({ meal_id: 42, rating: 4, replayed: true })
  })

  it('is still read as already cooked after a reload', async () => {
    postCook.mockResolvedValue({ ...COOKED, idempotent_replay: true })
    await cookDay1()
    act(() => root?.unmount())
    host?.remove()
    createMealPlan.mockResolvedValue(afterCook({}))

    await mount()

    expect(dayEl(1).querySelector('[data-testid="cooked-line"]')?.textContent).toContain(
      'Already cooked and logged earlier',
    )
    expect(dayEl(1).textContent).not.toContain('Its ingredients came off your pantry')
  })

  it('a genuine cook still shows its receipt and says the ingredients came off', async () => {
    postCook.mockResolvedValue({
      ...COOKED,
      deducted: [
        {
          name: 'Butter',
          before: 500,
          after: 475,
          quantity_removed: 25,
          quantity_requested: 25,
          short_by: 0,
          unit: 'g',
        },
      ],
    })

    await cookDay1()

    const card = dayEl(1)
    expect(card.querySelector('[data-testid="cooked-line"]')?.textContent).toContain(
      'Its ingredients came off your pantry',
    )
    expect(card.querySelector('[data-testid="plan-cook-receipt"]')?.textContent).toContain('Butter')
    const stored = JSON.parse(localStorage.getItem(PLAN_STORAGE_KEY) ?? '{}')
    expect(stored.cooked['1'].replayed).toBeUndefined()
    expect(stored.cooked['1'].receipt).toBeDefined()
  })
})

describe('a second tab', () => {
  // The fixture plan is dated Dec 15-19 2026: pin the clock so it is not "over" whenever this suite runs.
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(new Date('2026-12-16T12:00:00Z'))
  })
  afterEach(() => vi.useRealTimers())

  const stored = (): Record<string, unknown> =>
    JSON.parse(localStorage.getItem(PLAN_STORAGE_KEY) ?? 'null') as Record<string, unknown>
  const planKeyWrites = (spy: ReturnType<typeof vi.spyOn>): number =>
    spy.mock.calls.filter((c: unknown[]) => c[0] === PLAN_STORAGE_KEY).length

  /** What another tab does: rewrites the stored plan, and (unless `quiet`) the browser tells this tab. */
  async function otherTab(
    change: (s: Record<string, unknown>) => Record<string, unknown> | null,
    { quiet = false, key = PLAN_STORAGE_KEY } = {},
  ): Promise<void> {
    const current = JSON.parse(localStorage.getItem(key) ?? 'null') as Record<string, unknown>
    const next = change(current)
    if (next === null) localStorage.removeItem(key)
    else localStorage.setItem(key, JSON.stringify({ ...next, savedAt: `other-${Math.random()}` }))
    if (!quiet)
      await act(async () => {
        window.dispatchEvent(new StorageEvent('storage', { key, storageArea: localStorage }))
      })
  }
  const cookedElsewhere = (s: Record<string, unknown>): Record<string, unknown> => {
    const p = s.plan as MealPlanResult
    return {
      ...s,
      plan: { ...p, days: p.days.map((d) => (d.day_index === 0 ? { ...d, state: 'done' } : d)) },
      cooked: { '0': { meal_id: 9, cooked_at: '2026-12-16T09:00:00Z', rating: null } },
    }
  }
  async function withPlan(): Promise<HTMLElement> {
    createMealPlan.mockResolvedValueOnce(FIRST)
    const page = await mount()
    await click(button('Generate plan', page))
    return page
  }
  const conflictBox = (): HTMLElement | null =>
    document.querySelector('[data-testid="plan-conflict"]')

  it('opening it with nothing changed raises no banner and writes nothing', async () => {
    const page = await withPlan()
    const spy = vi.spyOn(Storage.prototype, 'setItem')

    await otherTab((s) => s) // what a second tab's mount does: the same plan, saved again
    act(() => root?.unmount())
    host?.remove()
    createMealPlan.mockResolvedValue(FIRST)
    spy.mockClear()
    await mount() // and this is the second tab's own mount

    expect(conflictBox()).toBeNull()
    expect(planKeyWrites(spy)).toBe(0) // opened, changed nothing: nothing written
    void page
  })

  it('a change by the other tab is announced at once, and says nothing here would be lost', async () => {
    await withPlan()

    await otherTab(cookedElsewhere)

    expect(conflictBox()?.textContent).toContain('This plan was changed in another tab')
    expect(document.querySelector('[data-testid="plan-conflict-loss"]')?.textContent).toBe(
      'Nothing from this tab would be lost: you have not changed anything here since.',
    )
    expect(button('Lock', dayEl(1))?.disabled).toBe(true) // nothing can be done on the stale picture
    expect(button('Re-roll unlocked days')?.disabled).toBe(true)
  })

  it('a stale tab that edits anyway is refused, told what it would lose, and leaves the other tab’s plan alone', async () => {
    await withPlan()
    await otherTab(cookedElsewhere, { quiet: true }) // the event has not arrived yet
    const theirs = localStorage.getItem(PLAN_STORAGE_KEY)

    await click(button('Lock', dayEl(2)))
    await click(button('Lock', dayEl(3)))

    expect(localStorage.getItem(PLAN_STORAGE_KEY)).toBe(theirs) // refused: the other tab's plan stands
    expect((stored().plan as MealPlanResult).days[0]?.state).toBe('done')
    expect(conflictBox()).not.toBeNull()
    expect(document.querySelector('[data-testid="plan-conflict-loss"]')?.textContent).toContain(
      'Showing the current plan will discard the 1 lock you set here',
    )
  })

  it('"Show the current plan" takes the other tab’s plan, cooked day and all, and editing works again', async () => {
    await withPlan()
    await otherTab(cookedElsewhere, { quiet: true })
    await click(button('Lock', dayEl(2)))
    expect(conflictBox()).not.toBeNull()

    await click(button('Show the current plan'))

    expect(conflictBox()).toBeNull()
    expect(dayEl(0).textContent).toContain('cooked') // the cook the other tab logged is not lost
    expect(dayEl(2).textContent).not.toContain('locked') // what this tab did was dropped, as the banner said
    await click(button('Lock', dayEl(3)))
    await click(button('Lock', dayEl(4))) // two edits in a row: this tab agrees with what it just saved
    expect(conflictBox()).toBeNull()
    expect(stored().locks).toEqual([3, 4]) // and it saves again from here
    expect((stored().plan as MealPlanResult).days[0]?.state).toBe('done')
  })

  it('while the banner is up a tick on the shopping list is refused too, not saved over the other tab', async () => {
    const withList = planOf([day(0), day(1)], {
      grocery_list: {
        id: 1,
        status: 'active',
        created_at: 'x',
        sections: [
          {
            section: 'produce',
            items: [
              {
                name: 'onion',
                quantities: [{ quantity: 2, unit: null }],
                needed_for: ['A'],
                importance: 'important',
                section: 'produce',
                is_staple: false,
                verify_note: null,
                checked: false,
              },
            ],
          },
        ],
      } as unknown as GroceryList,
    })
    createMealPlan.mockResolvedValueOnce(withList)
    const page = await mount()
    await click(button('Generate plan', page))
    await otherTab(cookedElsewhere)
    const tick = page.querySelector('input[aria-label="Checked off: onion"]') as HTMLInputElement

    await click(tick)

    expect(stored().checked).toEqual([])
    expect(
      (page.querySelector('input[aria-label="Checked off: onion"]') as HTMLInputElement).checked,
    ).toBe(false) // and the tick is not shown either: the picture is stale and nothing can be done on it
  })

  it('confirming and then starting another plan raises no banner of its own', async () => {
    const page = await withPlan()
    await click(button('Confirm this plan', page))
    createMealPlan.mockResolvedValueOnce(planOf([day(0, 'n0'), day(1, 'n1')]))
    await click(button('Start a new plan', page))
    await click(button('Generate the new plan', page))

    expect(conflictBox()).toBeNull()
    expect((stored().plan as MealPlanResult).days).toHaveLength(2) // the new draft was saved
  })

  it('never takes the other tab’s plan without being asked', async () => {
    await withPlan()
    await otherTab(cookedElsewhere)

    expect(dayEl(0).textContent).not.toContain('cooked') // still this tab's picture, until the button is pressed
    expect(conflictBox()).not.toBeNull()
  })

  it('a rewrite that only changes when it was saved is not a change', async () => {
    await withPlan()

    await otherTab((s) => s)

    expect(conflictBox()).toBeNull()
    await click(button('Lock', dayEl(1)))
    expect(stored().locks).toEqual([1])
  })

  it('what re-rolls had shown survives: a refused re-roll leaves the other tab’s memory, and showing it takes that', async () => {
    const page = await withPlan()
    createMealPlan.mockResolvedValueOnce(planOf([0, 1, 2, 3, 4].map((i) => day(i, `a${i}`))))
    await click(button('Re-roll unlocked days', page))
    const remembered = stored().rolledPast as string[]
    expect(remembered).toHaveLength(5)
    await otherTab(
      (s) => ({ ...cookedElsewhere(s), rolledPast: [...remembered, 'seen-elsewhere'] }),
      {
        quiet: true,
      },
    )
    const theirs = localStorage.getItem(PLAN_STORAGE_KEY)

    createMealPlan.mockResolvedValueOnce(planOf([0, 1, 2, 3, 4].map((i) => day(i, `b${i}`))))
    await click(button('Re-roll unlocked days', page))

    expect(localStorage.getItem(PLAN_STORAGE_KEY)).toBe(theirs) // this tab's re-roll was not written over it
    expect(stored().rolledPast).toContain('seen-elsewhere')
    await click(button('Show the current plan'))
    createMealPlan.mockClear()
    createMealPlan.mockResolvedValueOnce(planOf([0, 1, 2, 3, 4].map((i) => day(i, `c${i}`))))
    await click(button('Re-roll unlocked days', page))
    expect(lastRequest().exclude_recipe_ids).toContain('seen-elsewhere') // the memory is the other tab's now
  })

  it('the plan being confirmed or removed in another tab is said as that', async () => {
    await withPlan()

    await otherTab(() => null)

    expect(conflictBox()?.textContent).toContain('confirmed, replaced or removed in another tab')
  })

  it('a change to the slot this tab is not showing does not raise a banner', async () => {
    await withPlan() // this tab shows the draft
    localStorage.setItem(
      ACTIVE_PLAN_STORAGE_KEY,
      JSON.stringify({
        version: 1,
        savedAt: 'other',
        settings: stored().settings,
        plan: FIRST,
        locks: [],
        cooked: {},
        checked: [],
        confirmed: { planId: 'p-elsewhere', confirmedAt: '2026-12-16T09:00:00Z' },
      }),
    )
    await act(async () => {
      window.dispatchEvent(
        new StorageEvent('storage', { key: ACTIVE_PLAN_STORAGE_KEY, storageArea: localStorage }),
      )
    })

    expect(conflictBox()).toBeNull()
    await click(button('Lock', dayEl(1)))
    expect(stored().locks).toEqual([1]) // and this tab can still edit
  })

  it('a plan saved before syncing existed is brought up to date once, and not again', async () => {
    createMealPlan.mockResolvedValueOnce(FIRST)
    const page = await mount()
    await click(button('Generate plan', page))
    await click(button('Confirm this plan', page))
    const raw = JSON.parse(localStorage.getItem(ACTIVE_PLAN_STORAGE_KEY) as string)
    delete raw.confirmed.syncedHash // a plan confirmed before the Grocery list's fingerprint was kept
    localStorage.setItem(ACTIVE_PLAN_STORAGE_KEY, JSON.stringify(raw))
    act(() => root?.unmount())
    host?.remove()
    createMealPlan.mockResolvedValue(FIRST)
    const spy = vi.spyOn(Storage.prototype, 'setItem')

    await mount()

    expect(spy.mock.calls.filter((c) => c[0] === ACTIVE_PLAN_STORAGE_KEY)).toHaveLength(1)
    expect(
      JSON.parse(localStorage.getItem(ACTIVE_PLAN_STORAGE_KEY) as string).confirmed.syncedHash,
    ).toBeTruthy()
  })
})
