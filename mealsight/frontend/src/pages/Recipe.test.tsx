import { act } from 'react'
import { createRoot } from 'react-dom/client'
import type { Root } from 'react-dom/client'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '@/api/client'
import { Recipe } from '@/pages/Recipe'
import type { ScaledRecipeResponse } from '@/types/recipe'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const getScaledRecipe = vi.fn()
vi.mock('@/api/recipes', () => ({
  getScaledRecipe: (...args: unknown[]) => getScaledRecipe(...args),
}))
vi.mock('@/components/recommend/result/CookThis', () => ({
  CookThis: (props: { recipeId: string; defaultServings: number; idempotencyKey?: string }) => (
    <div
      data-testid="cook-this"
      data-servings={props.defaultServings}
      data-key={props.idempotencyKey}
    >
      Cook {props.recipeId}
    </div>
  ),
}))

const data = (servings: number): ScaledRecipeResponse => ({
  recipe: {
    id: '53019',
    name: 'Pierogi',
    cuisine: 'Polish',
    meal_type: 'side',
    cook_time_minutes: 40,
    difficulty: null,
    servings_base: 4,
    dietary_tags: [],
    ingredients: [],
    steps: ['Make the dough.', 'Fill and boil.'],
    image_url: null,
  },
  scaled: {
    id: '53019',
    name: 'Pierogi',
    original_servings: 4,
    target_servings: servings,
    scale_factor: servings / 4,
    ingredients: [
      {
        name: 'flour',
        quantity_display: String(servings * 100),
        unit: 'g',
        importance: 'critical',
      },
    ],
    cook_time_minutes: 40,
    cook_time_adjusted: false,
    cook_time_note: null,
  },
  nutrition: null,
})

let root: Root | undefined
let host: HTMLElement | undefined
let search = ''

function Where() {
  search = useLocation().search
  return null
}

async function open(path: string): Promise<HTMLElement> {
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  await act(async () => {
    root?.render(
      <MemoryRouter initialEntries={[path]}>
        <Where />
        <Routes>
          <Route path="/recipe/:recipeId" element={<Recipe />} />
        </Routes>
      </MemoryRouter>,
    )
  })
  return host
}

const button = (page: HTMLElement, label: string) =>
  [...page.querySelectorAll('button')].find(
    (b) => b.textContent?.trim() === label || b.getAttribute('aria-label') === label,
  )

beforeEach(() => {
  getScaledRecipe.mockReset()
  search = ''
})
afterEach(() => {
  if (root) act(() => root?.unmount())
  host?.remove()
  root = undefined
})

describe('the recipe page', () => {
  it('says it is loading, then shows the recipe at its own serving count', async () => {
    let resolve: (value: ScaledRecipeResponse) => void = () => {}
    getScaledRecipe.mockReturnValue(new Promise((r) => (resolve = r)))
    const page = await open('/recipe/53019')
    expect(page.textContent).toContain('Loading the recipe')
    await act(async () => resolve(data(4)))
    expect(page.querySelector('h1')?.textContent).toBe('Pierogi')
    expect(page.textContent).toContain('400 g flour')
    expect(page.textContent).toContain('Make the dough.')
    expect(page.querySelector('[data-testid="servings-control"] output')?.textContent).toBe('4')
    expect(getScaledRecipe).toHaveBeenCalledWith('53019', null, expect.anything())
  })

  it('takes the serving count from the address', async () => {
    getScaledRecipe.mockImplementation((_id: string, servings: number | null) =>
      Promise.resolve(data(servings ?? 4)),
    )
    const page = await open('/recipe/53019?servings=6')
    expect(getScaledRecipe).toHaveBeenCalledWith('53019', 6, expect.anything())
    expect(page.querySelector('[data-testid="servings-control"] output')?.textContent).toBe('6')
  })

  it('ignores a serving count that is not a whole number in range', async () => {
    getScaledRecipe.mockImplementation(() => Promise.resolve(data(4)))
    await open('/recipe/53019?servings=0')
    expect(getScaledRecipe).toHaveBeenCalledWith('53019', null, expect.anything())
    act(() => root?.unmount())
    host?.remove()
    getScaledRecipe.mockClear()
    await open('/recipe/53019?servings=abc')
    expect(getScaledRecipe).toHaveBeenCalledWith('53019', null, expect.anything())
  })

  it('rescales when the serving count changes, and keeps it in the address', async () => {
    getScaledRecipe.mockImplementation((_id: string, servings: number | null) =>
      Promise.resolve(data(servings ?? 4)),
    )
    const page = await open('/recipe/53019')
    await act(async () => button(page, 'More servings')?.click())
    expect(getScaledRecipe).toHaveBeenLastCalledWith('53019', 5, expect.anything())
    expect(search).toBe('?servings=5')
    expect(page.textContent).toContain('500 g flour')
    await act(async () => button(page, 'Fewer servings')?.click())
    expect(page.querySelector('[data-testid="servings-control"] output')?.textContent).toBe('4')
  })

  it('does not go below one serving', async () => {
    getScaledRecipe.mockImplementation(() => Promise.resolve(data(1)))
    const page = await open('/recipe/53019?servings=1')
    expect((button(page, 'Fewer servings') as HTMLButtonElement).disabled).toBe(true)
  })

  it('offers the cook action at the page’s serving count, with a key for this visit', async () => {
    getScaledRecipe.mockImplementation(() => Promise.resolve(data(4)))
    const page = await open('/recipe/53019')
    const cook = page.querySelector('[data-testid="cook-this"]')
    expect(cook?.getAttribute('data-servings')).toBe('4')
    expect(cook?.getAttribute('data-key')).toMatch(/^recipe-page:53019:/)
  })

  it('says so when the recipe is not in the database, and offers a way back', async () => {
    getScaledRecipe.mockRejectedValue(
      new ApiError(404, { code: 'not_found', message: 'gone', trace_id: null }),
    )
    const page = await open('/recipe/nope')
    expect(page.querySelector('[role="alert"]')?.textContent).toContain(
      'not in the recipe database',
    )
    expect(button(page, '← Back')).toBeDefined()
    expect(page.querySelector('[data-testid="cook-this"]')).toBeNull()
  })

  it('shows any other failure with a retry, and the retry loads it', async () => {
    getScaledRecipe.mockRejectedValueOnce(new Error('network down'))
    const page = await open('/recipe/53019')
    expect(page.textContent).toContain('Could not load this recipe.')
    getScaledRecipe.mockResolvedValue(data(4))
    await act(async () => button(page, 'Try again')?.click())
    expect(page.querySelector('h1')?.textContent).toBe('Pierogi')
  })
})
