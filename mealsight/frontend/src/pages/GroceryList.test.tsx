import { act } from 'react'
import { createRoot } from 'react-dom/client'
import type { Root } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '@/api/client'

import { GroceryList } from '@/pages/GroceryList'
import type { GroceryList as GroceryListType } from '@/types/pantry'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const getGroceryList = vi.fn()
const setItemChecked = vi.fn()
const addGroceryItem = vi.fn()
const editGroceryItem = vi.fn()
const removeGroceryItems = vi.fn()
const restoreGroceryItems = vi.fn()
vi.mock('@/api/grocery', () => ({
  getGroceryList: (...a: unknown[]) => getGroceryList(...a),
  setItemChecked: (...a: unknown[]) => setItemChecked(...a),
  addGroceryItem: (...a: unknown[]) => addGroceryItem(...a),
  editGroceryItem: (...a: unknown[]) => editGroceryItem(...a),
  removeGroceryItems: (...a: unknown[]) => removeGroceryItems(...a),
  restoreGroceryItems: (...a: unknown[]) => restoreGroceryItems(...a),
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
  addGroceryItem.mockReset()
  editGroceryItem.mockReset()
  removeGroceryItems.mockReset()
  restoreGroceryItems.mockReset()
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

const button = (page: HTMLElement, label: string): HTMLButtonElement | undefined =>
  [...page.querySelectorAll('button')].find(
    (b) => b.textContent?.trim() === label || b.getAttribute('aria-label') === label,
  )

const setValue = async (el: Element | null, value: string): Promise<void> => {
  const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set
  await act(async () => {
    set?.call(el, value)
    el?.dispatchEvent(new Event('input', { bubbles: true }))
  })
}

const mainNames = (page: HTMLElement): string[] =>
  [...page.querySelectorAll('section ul')]
    .filter((ul) => !ul.closest('[data-testid="in-basket"]'))
    .flatMap((ul) => [...ul.querySelectorAll('li')].map((li) => li.textContent ?? ''))

describe('checked items shorten the list', () => {
  it('moves ticked items into an "In the basket" group and keeps the rest in the main list', async () => {
    const page = await mount()
    const basket = page.querySelector('[data-testid="in-basket"]')
    expect(basket?.textContent).toContain('In the basket (1)')
    expect(basket?.textContent).toContain('2 pears')
    expect(mainNames(page).join('|')).toContain('2 leeks')
    expect(mainNames(page).join('|')).not.toContain('2 pears')

    await act(async () => box(page, 'leek').click())
    expect(page.querySelector('[data-testid="in-basket"]')?.textContent).toContain(
      'In the basket (2)',
    )
    expect(page.querySelector('[data-testid="all-in-basket"]')).not.toBeNull()
  })
})

describe('adding by hand', () => {
  it('sends the name, quantity and unit, and shows the list the server answers with', async () => {
    const withMilk: GroceryListType = {
      ...LIST,
      sections: [
        ...LIST.sections,
        {
          section: 'dairy',
          items: [
            {
              name: 'milk',
              quantities: [{ quantity: 2, unit: 'l' }],
              quantity_text: '2 l milk',
              needed_for: [],
              importance: 'important',
              section: 'dairy',
              is_staple: false,
              verify_note: null,
              manual: true,
              checked: false,
            },
          ],
        },
      ],
    }
    addGroceryItem.mockResolvedValue(withMilk)
    const page = await mount()

    await setValue(page.querySelector('input[aria-label="Item to add"]'), 'milk')
    await setValue(page.querySelector('input[aria-label="Quantity to add"]'), '2')
    await setValue(page.querySelector('input[aria-label="Unit to add"]'), 'l')
    await act(async () => button(page, 'Add')?.click())

    expect(addGroceryItem).toHaveBeenCalledWith('milk', 2, 'l')
    expect(page.textContent).toContain('dairy')
    expect(page.textContent).toContain('2 l milk')
    expect(page.textContent).toContain('added by you')
  })

  it('says why when the item is refused', async () => {
    addGroceryItem.mockRejectedValue(
      new ApiError(409, {
        code: 'conflict',
        message: 'milk is already on your list.',
        trace_id: null,
      }),
    )
    const page = await mount()
    await setValue(page.querySelector('input[aria-label="Item to add"]'), 'milk')
    await act(async () => button(page, 'Add')?.click())
    expect(page.querySelector('[role="alert"]')?.textContent).toBe('milk is already on your list.')
  })

  it('works when there is no list yet', async () => {
    getGroceryList.mockRejectedValue(
      new ApiError(404, { code: 'not_found', message: 'none', trace_id: null }),
    )
    addGroceryItem.mockResolvedValue(LIST)
    const page = await mount()
    expect(page.querySelector('input[aria-label="Item to add"]')).not.toBeNull()
    await setValue(page.querySelector('input[aria-label="Item to add"]'), 'leek')
    await act(async () => button(page, 'Add')?.click())
    expect(page.textContent).toContain('2 leeks')
  })
})

describe('editing in place', () => {
  it('changes only what was changed', async () => {
    editGroceryItem.mockResolvedValue(LIST)
    const page = await mount()
    await act(async () => button(page, 'Edit leek')?.click())
    await setValue(page.querySelector('input[aria-label="Quantity for leek"]'), '5')
    await act(async () => button(page, 'Save')?.click())
    expect(editGroceryItem).toHaveBeenCalledWith(9, 'leek', { quantity: 5 })
  })

  it('does nothing when nothing changed, and shows the refusal when the server refuses', async () => {
    const page = await mount()
    await act(async () => button(page, 'Edit leek')?.click())
    await act(async () => button(page, 'Save')?.click())
    expect(editGroceryItem).not.toHaveBeenCalled()

    editGroceryItem.mockRejectedValue(
      new ApiError(409, {
        code: 'conflict',
        message: 'pear is already on your list.',
        trace_id: null,
      }),
    )
    await act(async () => button(page, 'Edit leek')?.click())
    await setValue(page.querySelector('input[aria-label="Name for leek"]'), 'pear')
    await act(async () => button(page, 'Save')?.click())
    expect(page.textContent).toContain('pear is already on your list.')
  })
})

describe('delete and undo', () => {
  const removedLeek = LIST.sections[0]!.items[0]!

  it('removes at once, offers an undo, and puts the item back when it is used', async () => {
    removeGroceryItems.mockResolvedValue({
      list: { ...LIST, sections: [{ ...LIST.sections[0]!, items: [LIST.sections[0]!.items[1]!] }] },
      removed: [removedLeek],
    })
    restoreGroceryItems.mockResolvedValue(LIST)
    const page = await mount()

    await act(async () => button(page, 'Remove leek')?.click())
    expect(removeGroceryItems).toHaveBeenCalledWith(9, { itemNames: ['leek'] })
    expect(page.querySelector('[data-testid="undo-bar"]')?.textContent).toContain('Removed leek.')
    expect(page.querySelector('input[aria-label="Checked off: leek"]')).toBeNull()

    await act(async () => button(page, 'Undo')?.click())
    expect(restoreGroceryItems).toHaveBeenCalledWith(9, [removedLeek])
    expect(page.querySelector('[data-testid="undo-bar"]')).toBeNull()
    expect(page.querySelector('input[aria-label="Checked off: leek"]')).not.toBeNull()
  })

  it('stops offering the undo after fifteen seconds', async () => {
    vi.useFakeTimers()
    try {
      removeGroceryItems.mockResolvedValue({
        list: { ...LIST, sections: [] },
        removed: [removedLeek],
      })
      const page = await mount()
      await act(async () => button(page, 'Remove leek')?.click())
      expect(page.querySelector('[data-testid="undo-bar"]')).not.toBeNull()
      await act(async () => {
        vi.advanceTimersByTime(14_000)
      })
      expect(page.querySelector('[data-testid="undo-bar"]')).not.toBeNull()
      await act(async () => {
        vi.advanceTimersByTime(1_500)
      })
      expect(page.querySelector('[data-testid="undo-bar"]')).toBeNull()
    } finally {
      vi.useRealTimers()
    }
  })
})

describe('clear completed', () => {
  it('asks first, naming the count, and does nothing on cancel', async () => {
    const page = await mount()
    await act(async () => button(page, 'Clear completed (1)')?.click())
    expect(page.querySelector('[data-testid="clear-completed"]')?.textContent).toContain(
      'Remove the 1 ticked item from the list?',
    )
    await act(async () => button(page, 'Cancel')?.click())
    expect(removeGroceryItems).not.toHaveBeenCalled()
    expect(button(page, 'Clear completed (1)')).toBeDefined()
  })

  it('removes the ticked items on confirm and offers the undo', async () => {
    const pear = LIST.sections[0]!.items[1]!
    removeGroceryItems.mockResolvedValue({
      list: { ...LIST, sections: [{ ...LIST.sections[0]!, items: [LIST.sections[0]!.items[0]!] }] },
      removed: [pear],
    })
    const page = await mount()
    await act(async () => button(page, 'Clear completed (1)')?.click())
    await act(async () => button(page, 'Yes, remove 1')?.click())

    expect(removeGroceryItems).toHaveBeenCalledWith(9, { checkedOnly: true })
    expect(page.querySelector('[data-testid="undo-bar"]')?.textContent).toContain(
      'Cleared 1 ticked item.',
    )
    expect(page.querySelector('[data-testid="in-basket"]')).toBeNull()
  })
})
