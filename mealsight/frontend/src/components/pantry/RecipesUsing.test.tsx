import { act } from 'react'
import { createRoot } from 'react-dom/client'
import type { Root } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '@/api/client'
import { RECIPES_SHOWN, RecipesUsing } from '@/components/pantry/RecipesUsing'
import type { ReverseMatchedRecipe, ReverseSearchResults } from '@/types/recipe'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const getRecipeByIngredients = vi.fn()
vi.mock('@/api/recipes', () => ({
  getRecipeByIngredients: (...args: unknown[]) => getRecipeByIngredients(...args),
}))

const recipe = (n: number): ReverseMatchedRecipe => ({
  id: String(1000 + n),
  name: `Recipe ${n}`,
  cuisine: null,
  meal_type: null,
  cook_time_minutes: n % 2 === 0 ? 30 : null,
  match_percentage: 1,
  matched_ingredient_names: ['Onion'],
  recipe_ingredient_count: 5,
})
const answer = (count: number, total = count): ReverseSearchResults => ({
  results: Array.from({ length: count }, (_, i) => recipe(i + 1)),
  total_matched: total,
})

let root: Root | undefined
let host: HTMLElement | undefined

async function mount(): Promise<HTMLElement> {
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  await act(async () => {
    root?.render(
      <MemoryRouter>
        <RecipesUsing name="onion" label="onion" />
      </MemoryRouter>,
    )
  })
  return host
}
const toggle = (el: HTMLElement) =>
  el.querySelector('[data-testid="recipes-using-toggle"]') as HTMLButtonElement

beforeEach(() => getRecipeByIngredients.mockReset())
afterEach(() => {
  if (root) act(() => root?.unmount())
  host?.remove()
  root = undefined
})

describe('recipes that use an expiring item', () => {
  it('is collapsed and asks for nothing until it is opened', async () => {
    const el = await mount()
    expect(getRecipeByIngredients).not.toHaveBeenCalled()
    expect(toggle(el).getAttribute('aria-expanded')).toBe('false')
    expect(el.querySelector('[data-testid="recipes-using-list"]')).toBeNull()
  })

  it('fetches once on open, asking about the item alone, and lists each recipe linking to its page', async () => {
    getRecipeByIngredients.mockResolvedValue(answer(3))
    const el = await mount()
    await act(async () => toggle(el).click())
    expect(getRecipeByIngredients).toHaveBeenCalledTimes(1)
    expect(getRecipeByIngredients.mock.calls[0]?.[0]).toEqual(['onion'])
    const links = [...el.querySelectorAll('[data-testid="recipes-using-list"] a')]
    expect(links.map((a) => a.getAttribute('href'))).toEqual([
      '/recipe/1001',
      '/recipe/1002',
      '/recipe/1003',
    ])
    expect(links.map((a) => a.textContent)).toEqual(['Recipe 1', 'Recipe 2', 'Recipe 3'])
    expect(el.querySelector('[data-testid="recipes-using-more"]')).toBeNull()
    expect(toggle(el).getAttribute('aria-expanded')).toBe('true')
  })

  it('reuses the answer when closed and reopened', async () => {
    getRecipeByIngredients.mockResolvedValue(answer(2))
    const el = await mount()
    await act(async () => toggle(el).click())
    await act(async () => toggle(el).click())
    expect(el.querySelector('[data-testid="recipes-using-list"]')).toBeNull()
    await act(async () => toggle(el).click())
    expect(getRecipeByIngredients).toHaveBeenCalledTimes(1)
    expect(el.querySelectorAll('[data-testid="recipes-using-list"] a')).toHaveLength(2)
  })

  it('caps the list and says how many more there are, from the real total', async () => {
    getRecipeByIngredients.mockResolvedValue(answer(20, 84)) // the endpoint returns 20 of 84
    const el = await mount()
    await act(async () => toggle(el).click())
    expect(el.querySelectorAll('[data-testid="recipes-using-list"] a')).toHaveLength(RECIPES_SHOWN)
    expect(el.querySelector('[data-testid="recipes-using-more"]')?.textContent).toBe(
      `and ${84 - RECIPES_SHOWN} more recipes use it`,
    )
  })

  it('says "recipe uses" for exactly one more', async () => {
    getRecipeByIngredients.mockResolvedValue(answer(RECIPES_SHOWN + 1))
    const el = await mount()
    await act(async () => toggle(el).click())
    expect(el.querySelector('[data-testid="recipes-using-more"]')?.textContent).toBe(
      'and 1 more recipe uses it',
    )
  })

  it('says so when no recipe uses it, instead of an empty box', async () => {
    getRecipeByIngredients.mockResolvedValue(answer(0))
    const el = await mount()
    await act(async () => toggle(el).click())
    expect(el.querySelector('[data-testid="recipes-using-empty"]')?.textContent).toBe(
      'No recipe in the collection uses onion.',
    )
    expect(el.querySelector('[data-testid="recipes-using-list"]')).toBeNull()
  })

  it('shows a failure with a retry, and the retry asks again', async () => {
    getRecipeByIngredients.mockRejectedValueOnce(new Error('network'))
    const el = await mount()
    await act(async () => toggle(el).click())
    expect(el.querySelector('[role="alert"]')?.textContent).toContain('Could not look up recipes')
    getRecipeByIngredients.mockResolvedValue(answer(1))
    const retry = [...el.querySelectorAll('button')].find((b) => b.textContent === 'Try again')
    await act(async () => retry?.click())
    expect(getRecipeByIngredients).toHaveBeenCalledTimes(2)
    expect(el.querySelectorAll('[data-testid="recipes-using-list"] a')).toHaveLength(1)
  })

  it("shows the server's own message for an API error", async () => {
    getRecipeByIngredients.mockRejectedValueOnce(
      new ApiError(503, {
        code: 'service_unavailable',
        message: 'Recipes are unavailable.',
        trace_id: null,
      }),
    )
    const el = await mount()
    await act(async () => toggle(el).click())
    expect(el.querySelector('[role="alert"]')?.textContent).toContain('Recipes are unavailable.')
  })
})
