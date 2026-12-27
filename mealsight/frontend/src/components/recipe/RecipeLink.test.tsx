import { act } from 'react'
import { createRoot } from 'react-dom/client'
import type { Root } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { KeptCard } from '@/components/kept/KeptCard'
import { RecipeLink } from '@/components/recipe/RecipeLink'
import { RecreatedSection } from '@/components/history/RecreatedSection'
import { MissingAndSubstitutions } from '@/components/recommend/result/MissingAndSubstitutions'
import { recipePath } from '@/lib/recipePath'
import type { KeptStatus } from '@/types/kept'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const getScaledRecipe = vi.fn()
vi.mock('@/api/recipes', () => ({
  getScaledRecipe: (...args: unknown[]) => getScaledRecipe(...args),
}))
vi.mock('@/api/kept', () => ({ dropKept: vi.fn() }))
vi.mock('@/api/grocery', () => ({ addGroceryItem: vi.fn() }))
vi.mock('@/components/recommend/result/CookThis', () => ({ CookThis: () => <div /> }))

let root: Root | undefined
let host: HTMLElement | undefined

async function mount(node: React.ReactNode): Promise<HTMLElement> {
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  await act(async () => {
    root?.render(<MemoryRouter>{node}</MemoryRouter>)
  })
  return host
}
afterEach(() => {
  if (root) act(() => root?.unmount())
  host?.remove()
  root = undefined
})

describe('recipePath', () => {
  it('encodes the id and carries a serving count only when there is one', () => {
    expect(recipePath('53019')).toBe('/recipe/53019')
    expect(recipePath('a b/c', 4)).toBe('/recipe/a%20b%2Fc?servings=4')
    expect(recipePath('53019', null)).toBe('/recipe/53019')
  })
})

describe('RecipeLink', () => {
  it('links when there is a recipe, and is plain text when there is none', async () => {
    const withId = await mount(<RecipeLink recipeId="r1">Pierogi</RecipeLink>)
    expect(withId.querySelector('a')?.getAttribute('href')).toBe('/recipe/r1')
    act(() => root?.unmount())
    host?.remove()
    const without = await mount(<RecipeLink recipeId={null}>Pierogi</RecipeLink>)
    expect(without.querySelector('a')).toBeNull()
    expect(without.textContent).toBe('Pierogi')
  })
})

describe('History: the rebuilt recipe', () => {
  it('links to the recipe page at the recorded serving count, once it has been rebuilt', async () => {
    getScaledRecipe.mockResolvedValue({
      recipe: { cuisine: null, steps: [] },
      scaled: {
        name: 'Pierogi',
        target_servings: 2,
        ingredients: [],
        cook_time_minutes: null,
        cook_time_adjusted: false,
        cook_time_note: null,
      },
      nutrition: null,
    })
    const page = await mount(<RecreatedSection recipeId="53019" servings={2} caveat="x" />)
    expect([...page.querySelectorAll('a')].map((a) => a.getAttribute('href'))).toEqual([
      '/recipe/53019?servings=2',
    ])
  })

  it('offers no link when the recipe could not be rebuilt', async () => {
    getScaledRecipe.mockRejectedValue(new Error('down'))
    const page = await mount(<RecreatedSection recipeId="53019" servings={2} caveat="x" />)
    expect(page.querySelector('a')).toBeNull()
  })
})

describe('the recommendation’s grocery section', () => {
  it('links to the grocery page', async () => {
    const page = await mount(
      <MissingAndSubstitutions
        missingIngredients={[]}
        substitutions={undefined}
        groceryList={{
          id: 1,
          status: 'active',
          created_at: '2026-12-26',
          sections: [
            {
              section: 'produce',
              items: [
                {
                  name: 'lime',
                  quantities: [],
                  needed_for: [],
                  importance: 'important',
                  section: 'produce',
                  is_staple: false,
                  verify_note: null,
                  checked: false,
                },
              ],
            },
          ],
        }}
      />,
    )
    expect(page.querySelector('a[href="/grocery-list"]')?.textContent).toContain('grocery list')
  })
})

describe('the kept card', () => {
  const status: KeptStatus = {
    kept: {
      session_id: 's1',
      recipe_id: 'r1',
      recipe_name: 'Pierogi',
      servings: 2,
      item_names: ['flour'],
      kept_at: '2026-12-14T10:00:00',
    },
    recipe_exists: true,
    ready: false,
    total: 1,
    have: 0,
    still_needed: ['flour'],
    newly_missing: [],
    age_days: 1,
  }
  const card = (extra: { showGroceryLink?: boolean }) => (
    <KeptCard
      status={status}
      onChanged={vi.fn()}
      onDropped={vi.fn()}
      onCooked={vi.fn()}
      showCook
      showRecipeToggle={false}
      {...extra}
    />
  )

  it('links to the grocery page where the page asks for it', async () => {
    const page = await mount(card({ showGroceryLink: true }))
    expect(page.querySelector('a[href="/grocery-list"]')).not.toBeNull()
  })

  it('does not link to the page it is already on', async () => {
    const page = await mount(card({}))
    expect(page.querySelector('a[href="/grocery-list"]')).toBeNull()
  })
})
