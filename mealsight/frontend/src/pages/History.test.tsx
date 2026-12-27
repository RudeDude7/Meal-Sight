import { act } from 'react'
import { createRoot } from 'react-dom/client'
import type { Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { History } from '@/pages/History'
import type { InteractionRecord, MealHistoryEntry } from '@/types/profile'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const getScaledRecipe = vi.fn()
vi.mock('@/api/recipes', () => ({
  getScaledRecipe: (...args: unknown[]) => getScaledRecipe(...args),
}))
vi.mock('@/lib/useRecipeIconCategory', () => ({ useRecipeIconCategory: () => null }))

const MEAL: MealHistoryEntry = {
  id: 1,
  recipe_id: '53019',
  recipe_name: 'Pierogi',
  cuisine: 'Polish',
  meal_type: 'side',
  date: '2026-12-13',
  rating: 4,
  servings_made: 2,
  ingredients_used: ['flour', 'butter'],
  notes: 'a bit salty',
  cooked_at: '2026-12-13T18:00:00',
}

const INTERACTION: InteractionRecord = {
  id: 704,
  created_at: '2026-12-13T16:35:06',
  trace_id: 't',
  modalities: ['text'],
  text_input: 'something quick',
  voice_transcript: null,
  ingredients_summary: null,
  merged_constraints: { servings: 2 },
  recommended_recipe_id: '53019',
  recommended_recipe_name: 'Pierogi',
  any_cookable: true,
  top_match_score: 0.74,
  final_response: 'Pierogi\n\nIngredient match: 0.74',
}

let mealsResponse: MealHistoryEntry[] = [MEAL]
const historyCalls: unknown[][] = []
vi.mock('@/api/history', () => ({
  getHistory: (...args: unknown[]) => {
    historyCalls.push(args)
    return Promise.resolve({ meals: mealsResponse })
  },
  rateMeal: vi.fn(),
}))
vi.mock('@/api/interactions', () => ({
  getInteractions: () => Promise.resolve({ interactions: [INTERACTION] }),
}))

let root: Root | undefined
let container: HTMLElement | undefined

async function render(): Promise<HTMLElement> {
  container = document.createElement('div')
  document.body.append(container)
  root = createRoot(container)
  await act(async () => {
    root?.render(<History />)
  })
  return container
}

function button(host: HTMLElement, text: string): HTMLButtonElement {
  const found = [...host.querySelectorAll('button')].find((b) => b.textContent?.trim() === text)
  if (!found) throw new Error(`no button "${text}"`)
  return found
}

beforeEach(() => {
  mealsResponse = [MEAL]
  historyCalls.length = 0
  getScaledRecipe.mockReset()
  getScaledRecipe.mockReturnValue(new Promise(() => {}))
})
afterEach(() => {
  if (root) act(() => root?.unmount())
  container?.remove()
  root = undefined
  container = undefined
})

describe('History: every entry opens', () => {
  it('opens a cooked meal to what was recorded and the rebuilt recipe', async () => {
    const host = await render()
    await act(async () => button(host, 'Open meal').click())

    const recorded = host.querySelector('section[aria-label="As recorded"]')?.textContent
    expect(recorded).toContain('2 serving(s) made')
    expect(recorded).toContain('rated 4/5')
    expect(recorded).toContain('flour, butter')
    expect(recorded).toContain('a bit salty')
    expect(host.querySelector('section[aria-label="Recreated"]')).not.toBeNull()
    expect(getScaledRecipe.mock.calls[0]?.slice(0, 2)).toEqual(['53019', 2])
    await act(async () => button(host, 'Close').click())
    expect(host.querySelector('section[aria-label="As recorded"]')).toBeNull()
  })

  it('opens a past request to its recorded verdict and the rebuilt recipe', async () => {
    const host = await render()
    await act(async () => button(host, 'Requests').click())
    await act(async () => button(host, 'Open recommendation').click())

    expect(host.querySelector('section[aria-label="As recorded"]')?.textContent).toContain('74%')
    expect(host.querySelector('section[aria-label="Recreated"]')).not.toBeNull()
  })
})

describe('History remembers the tab', () => {
  it('comes back on the tab that was open', async () => {
    sessionStorage.clear()
    const host = await render()
    await act(async () => button(host, 'Requests').click())
    act(() => root?.unmount())
    container?.remove()

    const again = await render()
    expect(again.textContent).toContain('something quick') // the Requests list, not Meals cooked
    expect(again.textContent).not.toContain('Rated 4/5')
    sessionStorage.clear()
  })
})

describe('History shows everything and says so', () => {
  it('asks for no window and shows meals from months ago, with what is shown stated', async () => {
    mealsResponse = [
      MEAL,
      { ...MEAL, id: 2, recipe_name: 'Older stew', date: '2026-10-02' },
      { ...MEAL, id: 3, recipe_name: 'Summer salad', date: '2026-08-25' },
    ]
    const host = await render()

    expect(historyCalls[0]).toEqual([]) // no days_back: the server returns every meal
    expect(host.textContent).toContain('Summer salad')
    expect(host.textContent).toContain('Older stew')
    expect(host.querySelector('[data-testid="meals-scope"]')?.textContent).toMatch(
      /All 3 meals you have logged, from .*Aug.* to .*Dec/,
    )
  })

  it('says how many requests are listed and that older ones are removed', async () => {
    const host = await render()
    await act(async () => button(host, 'Requests').click())
    expect(host.querySelector('[data-testid="requests-scope"]')?.textContent).toContain(
      'Your 1 most recent request. MealSight keeps a limited number of recent requests, so older ones are removed.',
    )
  })
})
