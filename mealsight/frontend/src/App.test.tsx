import { act } from 'react'
import { createRoot } from 'react-dom/client'
import type { Root } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { App } from '@/App'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const SHARED = vi.hoisted(() => ({
  recipe: {
    id: 'r1',
    name: 'Shared Pierogi',
    cuisine: 'Polish',
    meal_type: 'main',
    cook_time_minutes: 40,
    difficulty: null,
    servings_base: 4,
    dietary_tags: [],
    ingredients: [],
    steps: ['Cook it.'],
    image_url: null,
  },
  scaled: {
    id: 'r1',
    name: 'Shared Pierogi',
    original_servings: 4,
    target_servings: 4,
    scale_factor: 1,
    ingredients: [],
    cook_time_minutes: 40,
    cook_time_adjusted: false,
    cook_time_note: null,
  },
  nutrition: null,
}))
vi.mock('@/api/recipes', () => ({
  getScaledRecipe: vi.fn().mockResolvedValue(SHARED),
  getPantryCheck: vi.fn().mockResolvedValue({
    pantry_count: 3,
    can_cook: true,
    missing_ingredient_names: [],
    assumed_staples: [],
  }),
}))
Element.prototype.scrollTo = vi.fn()
window.scrollTo = vi.fn() as unknown as typeof window.scrollTo

let root: Root | undefined
let host: HTMLElement | undefined
beforeEach(() => {
  localStorage.clear() // a fresh visitor: no profile, onboarding never seen
  sessionStorage.clear()
})
afterEach(() => {
  if (root) act(() => root?.unmount())
  host?.remove()
  root = undefined
  host = undefined
})

async function open(path: string): Promise<HTMLElement> {
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  await act(async () => {
    root?.render(
      <MemoryRouter initialEntries={[path]}>
        <App />
      </MemoryRouter>,
    )
  })
  return host
}

describe('a fresh visitor opening a link they were sent', () => {
  it('sees the shared recipe, with no first-visit setup on top of it', async () => {
    const page = await open('/recipe/r1')
    expect(page.textContent).toContain('Shared Pierogi')
    expect(page.textContent).not.toContain('Tell us what you avoid')
    expect(page.querySelector('[role="dialog"], [role="alertdialog"]')).toBeNull()
  })

  it('is still offered the first-visit setup on the home page, where it belongs', async () => {
    const page = await open('/')
    expect(page.textContent).toContain('Tell us what you avoid')
    expect(page.querySelector('[data-testid="pitch"]')).not.toBeNull() // the app says what it does first
  })
})

describe('an address the app has no page for', () => {
  it('says so inside the navigation, names the address and offers a way home', async () => {
    const page = await open('/nonexistent')
    expect(page.querySelector('[data-testid="not-found"]')?.textContent).toContain('/nonexistent')
    expect(page.textContent).toContain('Page not found')
    expect(page.textContent).toContain('Pantry') // the navigation is still there
    expect(page.querySelector('[data-testid="not-found"] a')?.getAttribute('href')).toBe('/')
  })

  it('does not swallow a real page', async () => {
    const page = await open('/profile')
    expect(page.querySelector('[data-testid="not-found"]')).toBeNull()
  })
})
