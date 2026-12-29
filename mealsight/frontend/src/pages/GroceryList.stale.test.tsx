import { act } from 'react'
import { createRoot } from 'react-dom/client'
import type { Root } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ACTIVE_PLAN_STORAGE_KEY, loadStoredPlan, planListHash } from '@/lib/planState'
import { GroceryList } from '@/pages/GroceryList'
import type { MealPlanResult } from '@/types/mealPlan'
import type { GroceryList as GroceryListType } from '@/types/pantry'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const getGroceryList = vi.fn()
const putPlanGroceryList = vi.fn()
const createMealPlan = vi.fn()
vi.mock('@/api/pantry', () => ({ getPantry: async () => ({ items: [], count: 0 }) }))
vi.mock('@/api/mealPlan', () => ({ createMealPlan: (...a: unknown[]) => createMealPlan(...a) }))
vi.mock('@/api/grocery', () => ({
  getGrocerySuggestions: async () => [],
  dismissGrocerySuggestions: async () => undefined,
  stockGroceryItems: vi.fn(),
  getGroceryList: (...a: unknown[]) => getGroceryList(...a),
  putPlanGroceryList: (...a: unknown[]) => putPlanGroceryList(...a),
  setItemChecked: vi.fn(),
  addGroceryItem: vi.fn(),
  editGroceryItem: vi.fn(),
  removeGroceryItems: vi.fn(),
  restoreGroceryItems: vi.fn(),
}))

const lineOf = (name: string, text: string) => ({
  name,
  quantities: [],
  quantity_text: text,
  amount_text: text,
  needed_for: [],
  needed_on: [],
  importance: 'important' as const,
  section: 'produce' as const,
  is_staple: false,
  verify_note: null,
  checked: false,
})
const planWith = (tomatoes: string, lock = false): MealPlanResult =>
  ({
    evaluated_at: '2099-12-10T09:00:00+00:00',
    start_date: '2099-12-15',
    total_distinct_ingredients: 1,
    grocery_list: { sections: [{ section: 'produce', items: [lineOf('tomato', tomatoes)] }] },
    days: [
      {
        state: 'planned',
        day_index: 0,
        date: '2099-12-15',
        locked: lock,
        recipe_id: 'r1',
        recipe_name: 'Shakshuka',
        cuisine: null,
        protein_type: null,
        servings: 2,
        match_score: 0.5,
        can_cook: false,
        uses_expiring_ingredient_names: [],
        expiring_uses: [],
        missing_ingredient_names: ['tomato'],
        shared_missing_ingredient_names: [],
        cuisine_repeat_forced: false,
        restriction_conflicts: [],
      },
    ],
  }) as unknown as MealPlanResult
const LIST = (text: string): GroceryListType => ({
  id: 9,
  status: 'active',
  created_at: '2099-12-10T10:00:00',
  plan: {
    plan_id: 'p1',
    start_date: '2099-12-15',
    end_date: '2099-12-15',
    day_count: 1,
    recipes: ['Shakshuka'],
  },
  sections: [{ section: 'produce', items: [lineOf('tomato', text)] }],
})

function holdPlan(plan: MealPlanResult): void {
  localStorage.setItem(
    ACTIVE_PLAN_STORAGE_KEY,
    JSON.stringify({
      version: 1,
      savedAt: '',
      settings: {
        days: '1',
        servings: '2',
        startDate: '2099-12-15',
        restrictions: [],
        avoidText: '',
        dislikes: [],
        maxCookTime: '',
      },
      plan,
      locks: [],
      cooked: {},
      checked: [],
      confirmed: {
        planId: 'p1',
        confirmedAt: '2099-12-10T10:00:00Z',
        syncedHash: planListHash(plan),
      },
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
        <GroceryList />
      </MemoryRouter>,
    )
  })
  await act(async () => {
    await Promise.resolve()
  })
  return host
}
beforeEach(() => {
  localStorage.clear()
  getGroceryList.mockReset()
  putPlanGroceryList.mockReset()
  createMealPlan.mockReset()
})
afterEach(() => {
  if (root) act(() => root?.unmount())
  host?.remove()
  root = undefined
  host = undefined
})

describe('the Grocery page knows when the pantry has moved under its list', () => {
  it('shows no banner when the pantry has not moved', async () => {
    holdPlan(planWith('2 tomatoes'))
    getGroceryList.mockResolvedValue(LIST('2 tomatoes'))
    createMealPlan.mockResolvedValue(planWith('2 tomatoes'))

    const page = await mount()

    expect(page.querySelector('[data-testid="list-stale"]')).toBeNull()
    expect(putPlanGroceryList).not.toHaveBeenCalled()
  })

  it('says the list is stale when the plan now needs more, and changes nothing until asked', async () => {
    holdPlan(planWith('2 tomatoes'))
    getGroceryList.mockResolvedValue(LIST('2 tomatoes'))
    createMealPlan.mockResolvedValue(planWith('4 tomatoes'))

    const page = await mount()

    expect(page.querySelector('[data-testid="list-stale"]')?.textContent).toContain(
      'Your pantry has changed since this list was made from your plan',
    )
    expect(putPlanGroceryList).not.toHaveBeenCalled() // never automatic
  })

  it('names the right cause when only the shared list is out of step with the plan', async () => {
    // The browser's plan and the pantry agree (same list both times), but the server list lacks a line the plan needs.
    holdPlan(planWith('2 tomatoes'))
    getGroceryList.mockResolvedValue({ ...LIST('2 tomatoes'), sections: [] })
    createMealPlan.mockResolvedValue(planWith('2 tomatoes'))

    const page = await mount()

    const text = page.querySelector('[data-testid="list-stale"]')?.textContent ?? ''
    expect(text).toContain('no longer matches your plan')
    expect(text).not.toContain('Your pantry has changed')
    expect(putPlanGroceryList).not.toHaveBeenCalled()
  })

  it('one click sends the new list, and the banner goes', async () => {
    holdPlan(planWith('2 tomatoes'))
    getGroceryList.mockResolvedValue(LIST('2 tomatoes'))
    createMealPlan.mockResolvedValue(planWith('4 tomatoes'))
    putPlanGroceryList.mockResolvedValue(LIST('4 tomatoes'))
    const page = await mount()

    const update = [...page.querySelectorAll('button')].find(
      (b) => b.textContent === 'Update the list',
    )
    await act(async () => {
      update?.click()
    })

    expect(putPlanGroceryList).toHaveBeenCalledTimes(1)
    const sent = putPlanGroceryList.mock.calls[0]?.[0] as {
      plan_id: string
      sections: { items: { quantity_text: string }[] }[]
    }
    expect(sent.plan_id).toBe('p1')
    // when the sections were worked out travels with them, so the server can tell what a purchase already counts
    expect((sent as { evaluated_at?: string }).evaluated_at).toBe('2099-12-10T09:00:00+00:00')
    expect(sent.sections[0]?.items[0]?.quantity_text).toBe('4 tomatoes')
    expect(page.querySelector('[data-testid="list-stale"]')).toBeNull()
    expect(page.textContent).toContain('4 tomatoes')
    // the plan this browser holds is brought in step, so the Meal Plan page agrees
    expect(loadStoredPlan('active')?.confirmed?.syncedHash).toBe(
      planListHash(planWith('4 tomatoes')),
    )
  })

  it('does the same for a locked day: the sums run for it like any other', async () => {
    holdPlan(planWith('2 tomatoes', true))
    getGroceryList.mockResolvedValue(LIST('2 tomatoes'))
    createMealPlan.mockResolvedValue(planWith('4 tomatoes', true))

    const page = await mount()

    expect(page.querySelector('[data-testid="list-stale"]')).not.toBeNull()
  })

  it('says nothing when the list is not the plan this browser holds', async () => {
    holdPlan(planWith('2 tomatoes'))
    getGroceryList.mockResolvedValue({
      ...LIST('2 tomatoes'),
      plan: { ...LIST('x').plan, plan_id: 'other' },
    })
    createMealPlan.mockResolvedValue(planWith('4 tomatoes'))

    const page = await mount()

    expect(page.querySelector('[data-testid="list-stale"]')).toBeNull()
    expect(createMealPlan).not.toHaveBeenCalled()
  })
})
