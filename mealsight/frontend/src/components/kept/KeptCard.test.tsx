import { act } from 'react'
import { createRoot } from 'react-dom/client'
import type { Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { KeptCard } from '@/components/kept/KeptCard'
import type { KeptStatus } from '@/types/kept'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const dropKept = vi.fn()
vi.mock('@/api/kept', () => ({ dropKept: (...a: unknown[]) => dropKept(...a) }))
const addGroceryItem = vi.fn()
vi.mock('@/api/grocery', () => ({ addGroceryItem: (...a: unknown[]) => addGroceryItem(...a) }))
vi.mock('@/components/recommend/result/CookThis', () => ({
  CookThis: () => <div data-testid="cook-this">Cook</div>,
}))
vi.mock('@/components/history/RecreatedSection', () => ({
  RecreatedSection: () => <div data-testid="recreated" />,
}))

const status = (extra: Partial<KeptStatus> = {}): KeptStatus => ({
  kept: {
    session_id: 's1',
    recipe_id: 'r1',
    recipe_name: 'Pierogi',
    servings: 2,
    item_names: ['flour', 'sour cream', 'baking powder', 'butter'],
    kept_at: '2026-12-14T10:00:00',
  },
  recipe_exists: true,
  ready: false,
  total: 4,
  have: 2,
  still_needed: ['baking powder', 'butter'],
  newly_missing: [],
  age_days: 1,
  ...extra,
})

let root: Root | undefined
let host: HTMLElement | undefined
const onChanged = vi.fn()
const onDropped = vi.fn()
const onCooked = vi.fn()

async function mount(
  s: KeptStatus,
  props: { showCook?: boolean; showRecipeToggle?: boolean } = {},
) {
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  await act(async () => {
    root?.render(
      <KeptCard
        status={s}
        onChanged={onChanged}
        onDropped={onDropped}
        onCooked={onCooked}
        showCook={props.showCook ?? true}
        showRecipeToggle={props.showRecipeToggle ?? true}
      />,
    )
  })
  return host
}
const button = (page: HTMLElement, label: string) =>
  [...page.querySelectorAll('button')].find((b) => b.textContent?.trim() === label)

beforeEach(() => {
  dropKept.mockReset()
  addGroceryItem.mockReset()
  onChanged.mockReset()
  onDropped.mockReset()
  onCooked.mockReset()
})
afterEach(() => {
  if (root) act(() => root?.unmount())
  host?.remove()
  root = undefined
  host = undefined
})

describe('while it is still waiting', () => {
  it('shows progress against the pantry, and what is still needed, with no Cook yet', async () => {
    const page = await mount(status())
    expect(page.querySelector('[data-testid="kept-progress"]')?.textContent).toBe(
      '2 of 4 ingredients now in your pantry.',
    )
    expect(page.querySelector('[role="meter"]')?.getAttribute('aria-valuenow')).toBe('50')
    expect(page.querySelector('[data-testid="kept-still-needed"]')?.textContent).toContain(
      'baking powder, butter',
    )
    expect(page.querySelector('[data-testid="cook-this"]')).toBeNull()
    expect(page.textContent).toContain('working toward')
  })

  it('says when every item is in the pantry but the recipe still cannot be cooked', async () => {
    const page = await mount(status({ have: 4, still_needed: [], critical_missing: ['egg'] }))
    expect(page.textContent).toContain(
      'Everything you were missing is in your pantry, but the recipe still cannot be cooked: it needs egg',
    )
  })
})

describe('when the pantry has what it needs', () => {
  it('the Cook action appears', async () => {
    const page = await mount(status({ ready: true, have: 4, still_needed: [] }))
    expect(page.querySelector('[data-testid="cook-this"]')).not.toBeNull()
    expect(page.textContent).toContain('ready to cook')
    expect(page.textContent).toContain('You have what it needs.')
  })

  it('a recipe that can already be cooked says so while items are still to buy, and keeps the Cook action', async () => {
    const page = await mount(status({ ready: true, have: 2, still_needed: ['butter'] }))
    expect(page.querySelector('[data-testid="cook-this"]')).not.toBeNull()
    expect(page.querySelector('[data-testid="kept-ready"]')?.textContent).toBe(
      'You can cook it now without butter, or shop for them first.',
    )
    expect(page.textContent).toContain('working toward')
  })

  it('does not add a second Cook where the recommendation on screen already has one', async () => {
    const page = await mount(status({ ready: true, have: 4, still_needed: [] }), {
      showCook: false,
    })
    expect(page.querySelector('[data-testid="cook-this"]')).toBeNull()
  })
})

describe('as it ages', () => {
  it('after a week says how long, and keeps it', async () => {
    const page = await mount(status({ age_days: 9 }))
    expect(page.querySelector('[data-testid="kept-stale"]')?.textContent).toContain('9 days ago')
    expect(page.querySelector('[data-testid="kept-stale"]')?.textContent).toContain(
      'until you cook it or drop it',
    )
  })

  it('says nothing about age when it is recent', async () => {
    expect(await mount(status({ age_days: 2 }))).toBeDefined()
    expect(document.querySelector('[data-testid="kept-stale"]')).toBeNull()
  })

  it('a removed recipe is said plainly, offers no Cook, and can only be dropped', async () => {
    const page = await mount(status({ recipe_exists: false, ready: false, have: 0 }))
    expect(page.querySelector('[data-testid="kept-removed"]')?.textContent).toContain(
      'no longer in the recipe database',
    )
    expect(page.textContent).toContain('recipe removed')
    expect(page.querySelector('[data-testid="kept-progress"]')).toBeNull()
    expect(button(page, 'Drop this')).toBeDefined()
  })

  it('a pantry that has changed says what the recipe needs now, and offers to add it', async () => {
    addGroceryItem.mockResolvedValue({})
    const page = await mount(status({ newly_missing: ['egg', 'milk'] }))
    expect(page.querySelector('[data-testid="kept-newly-missing"]')?.textContent).toContain(
      'it now also needs egg, milk',
    )
    await act(async () => button(page, 'Add to my list')?.click())
    expect(addGroceryItem).toHaveBeenCalledTimes(2)
    expect(onChanged).toHaveBeenCalled()
  })
})

describe('dropping on purpose', () => {
  it('asks first and says what it does to the list, and does nothing on cancel', async () => {
    const page = await mount(status())
    await act(async () => button(page, 'Drop this')?.click())
    expect(page.querySelector('[data-testid="kept-drop-confirm"]')?.textContent).toContain(
      'Drop Pierogi? The items nothing has been bought for leave your grocery list.',
    )
    await act(async () => button(page, 'Keep it')?.click())
    expect(dropKept).not.toHaveBeenCalled()
  })

  it('removes the commitment on confirm and reports what left the list', async () => {
    dropKept.mockResolvedValue({ list: null, removed: [{ name: 'butter' }, { name: 'flour' }] })
    const page = await mount(status())
    await act(async () => button(page, 'Drop this')?.click())
    await act(async () => button(page, 'Yes, drop it')?.click())
    expect(dropKept).toHaveBeenCalledWith(true)
    expect(onDropped).toHaveBeenCalledWith([{ name: 'butter' }, { name: 'flour' }])
  })
})

describe('the recipe', () => {
  it('can be opened where it is not otherwise on screen', async () => {
    const page = await mount(status())
    await act(async () => button(page, 'Show the recipe')?.click())
    expect(page.querySelector('[data-testid="recreated"]')).not.toBeNull()
  })
})
