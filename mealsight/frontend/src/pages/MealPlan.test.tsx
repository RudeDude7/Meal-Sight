import { act } from 'react'
import { createRoot } from 'react-dom/client'
import type { Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '@/api/client'
import { MealPlan } from '@/pages/MealPlan'
import { BrowserProfileProvider } from '@/lib/browserProfileProvider'
import { PROFILE_STORAGE_KEY } from '@/lib/browserProfile'
import { PLAN_STORAGE_KEY } from '@/lib/planState'
import type { MealPlanRequest, MealPlanResult, PlannedDay } from '@/types/mealPlan'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const createMealPlan = vi.fn()
vi.mock('@/api/mealPlan', () => ({ createMealPlan: (...a: unknown[]) => createMealPlan(...a) }))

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

let root: Root | undefined
let host: HTMLElement | undefined

async function mount(): Promise<HTMLElement> {
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  await act(async () => {
    root?.render(
      <BrowserProfileProvider>
        <MealPlan />
      </BrowserProfileProvider>,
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

  it('a swap opens one day, keeps the others, and excludes the recipe being replaced', async () => {
    await withPlan()
    createMealPlan.mockResolvedValueOnce(
      planOf([day(0), day(1), day(2, 'swapped'), day(3), day(4)]),
    )

    await click(button('Swap', dayEl(2)))

    const req = lastRequest()
    expect(req.day_specs?.map((s) => s.state)).toEqual([
      'locked',
      'locked',
      'open',
      'locked',
      'locked',
    ])
    expect(req.exclude_recipe_ids).toEqual(['r2'])
    expect(dayEl(2).textContent).toContain('Recipe swapped')
  })

  it('a swap with no alternative says so on that day and leaves the plan exactly as it was', async () => {
    await withPlan()
    createMealPlan.mockRejectedValueOnce(
      new ApiError(422, {
        code: 'plan_unsatisfiable',
        message: 'Day 3: nothing left',
        trace_id: null,
        day_index: 2,
      }),
    )

    await click(button('Swap', dayEl(2)))

    expect(dayEl(2).querySelector('[role="alert"]')?.textContent).toBe(
      'No other recipe fits Thu Dec 17 with the current pantry and settings. The plan is unchanged.',
    )
    expect(dayEl(2).textContent).toContain('Recipe r2')
    expect(dayEl(4).textContent).toContain('Recipe r4')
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
    const changed = planOf(FIRST.days, { pantry_fingerprint: 'bbb', total_distinct_ingredients: 5 })
    createMealPlan.mockResolvedValue(changed)

    const again = await mount()

    const notice = again.querySelector('[data-testid="pantry-drift"]')
    expect(notice?.textContent).toContain('You would now buy 5 distinct ingredients instead of 2')
    expect(again.querySelector('[data-testid="plan-range"]')?.textContent).toContain('2')
    await click(button('Update the shopping list', again))
    expect(again.querySelector('[data-testid="pantry-drift"]')).toBeNull()
    expect(again.querySelector('[data-testid="plan-range"]')?.textContent).toContain('5')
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

  it('a stored plan that is not a plan is ignored, and the page still opens', async () => {
    localStorage.setItem(PLAN_STORAGE_KEY, '{"version":1,"plan":{"days":[{"state":"nope"}]}}')

    const page = await mount()

    expect(button('Generate plan', page)).toBeDefined()
    expect(createMealPlan).not.toHaveBeenCalled()
  })
})
