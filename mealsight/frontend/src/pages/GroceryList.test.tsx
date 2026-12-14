import { act } from 'react'
import { createRoot } from 'react-dom/client'
import type { Root } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { GroceryList } from '@/pages/GroceryList'
import type { GroceryList as GroceryListType } from '@/types/pantry'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const getGroceryList = vi.fn()
const setItemChecked = vi.fn()
vi.mock('@/api/grocery', () => ({
  getGroceryList: (...a: unknown[]) => getGroceryList(...a),
  setItemChecked: (...a: unknown[]) => setItemChecked(...a),
}))

const LIST: GroceryListType = {
  id: 9,
  status: 'active',
  created_at: '2026-12-15T10:00:00',
  plan: {
    plan_id: 'p1',
    start_date: '2099-12-15',
    end_date: '2099-12-19',
    day_count: 5,
    recipes: ['Pierogi'],
  },
  sections: [
    {
      section: 'produce',
      items: ['leek', 'pear'].map((name) => ({
        name,
        quantities: [],
        quantity_text: `2 ${name}s`,
        needed_for: [],
        importance: 'important' as const,
        section: 'produce' as const,
        is_staple: false,
        verify_note: null,
        checked: name === 'pear',
      })),
    },
  ],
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
  return host
}

beforeEach(() => {
  getGroceryList.mockReset()
  setItemChecked.mockReset()
  getGroceryList.mockResolvedValue(LIST)
  setItemChecked.mockResolvedValue(LIST)
})
afterEach(() => {
  if (root) act(() => root?.unmount())
  host?.remove()
  root = undefined
  host = undefined
})

const box = (page: HTMLElement, name: string): HTMLInputElement =>
  page.querySelector(`input[aria-label="Checked off: ${name}"]`) as HTMLInputElement

describe('Grocery page for a confirmed plan', () => {
  it('says the list is the meal plan’s, which plan, and that the list is shared', async () => {
    const page = await mount()
    const header = page.querySelector('[data-testid="grocery-plan-header"]')?.textContent ?? ''
    expect(header).toContain('From your meal plan')
    expect(header).toContain('5 days')
    expect(header).toContain('shared with everyone using this demo')
  })

  it('shows the ticks the server holds, and saves a new tick with the list', async () => {
    const page = await mount()
    expect(box(page, 'pear').checked).toBe(true)
    expect(box(page, 'leek').checked).toBe(false)

    await act(async () => box(page, 'leek').click())

    expect(setItemChecked).toHaveBeenCalledWith(9, 'leek', true)
    expect(box(page, 'leek').checked).toBe(true)
  })

  it('puts a tick back and says so when it could not be saved', async () => {
    setItemChecked.mockRejectedValueOnce(new Error('offline'))
    const page = await mount()
    await act(async () => box(page, 'leek').click())
    expect(box(page, 'leek').checked).toBe(false)
    expect(page.querySelector('[role="alert"]')?.textContent).toContain('Could not save that tick')
  })

  it('a plan with nothing to buy still shows the plan and says so', async () => {
    getGroceryList.mockResolvedValue({ ...LIST, sections: [] })
    const page = await mount()
    expect(page.textContent).toContain('Nothing to buy')
    expect(page.querySelector('[data-testid="grocery-plan-header"]')).not.toBeNull()
  })
})
