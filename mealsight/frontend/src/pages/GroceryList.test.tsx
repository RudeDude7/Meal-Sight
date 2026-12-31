import { act } from 'react'
import { createRoot } from 'react-dom/client'
import type { Root } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '@/api/client'

import { ACTIVE_PLAN_STORAGE_KEY } from '@/lib/planState'
import { GroceryList } from '@/pages/GroceryList'
import type { GroceryList as GroceryListType, GroceryListItem, PantryItem } from '@/types/pantry'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const getGroceryList = vi.fn()
const setItemChecked = vi.fn()
const addGroceryItem = vi.fn()
const editGroceryItem = vi.fn()
const removeGroceryItems = vi.fn()
const restoreGroceryItems = vi.fn()
const getGrocerySuggestions = vi.fn()
const dismissGrocerySuggestions = vi.fn()
const stockGroceryItems = vi.fn()
const getPantry = vi.fn()
vi.mock('@/api/pantry', () => ({ getPantry: (...a: unknown[]) => getPantry(...a) }))
vi.mock('@/api/grocery', () => ({
  getGrocerySuggestions: (...a: unknown[]) => getGrocerySuggestions(...a),
  dismissGrocerySuggestions: (...a: unknown[]) => dismissGrocerySuggestions(...a),
  stockGroceryItems: (...a: unknown[]) => stockGroceryItems(...a),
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
        quantities: [{ quantity: 2, unit: null }],
        quantity_text: `2 ${name}s`,
        amount_text: '2',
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

/** A line of the fixture list, by name: a missing one is the test's mistake, not an `undefined` to carry about. */
function line(name: string): GroceryListItem {
  const found = LIST.sections.flatMap((s) => s.items).find((i) => i.name === name)
  if (!found) throw new Error(`no line ${name} in the fixture list`)
  return found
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
  localStorage.clear()
  getGroceryList.mockReset()
  setItemChecked.mockReset()
  addGroceryItem.mockReset()
  editGroceryItem.mockReset()
  removeGroceryItems.mockReset()
  restoreGroceryItems.mockReset()
  getGrocerySuggestions.mockReset()
  dismissGrocerySuggestions.mockReset()
  stockGroceryItems.mockReset()
  getPantry.mockReset()
  getGrocerySuggestions.mockResolvedValue([])
  dismissGrocerySuggestions.mockResolvedValue(undefined)
  getPantry.mockResolvedValue({ items: [], count: 0 })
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
  /** This browser holds the confirmed plan the list came from (it is stored beside the plan, in localStorage). */
  const holdPlan = (planId: string): void =>
    localStorage.setItem(
      ACTIVE_PLAN_STORAGE_KEY,
      JSON.stringify({
        version: 1,
        savedAt: '',
        settings: { startDate: '2099-12-15' },
        plan: {
          start_date: '2099-12-15',
          days: [{ state: 'off', day_index: 0, date: '2099-12-15', locked: false }],
        },
        locks: [],
        cooked: {},
        checked: [],
        confirmed: { planId, confirmedAt: '2099-12-14T10:00:00Z' },
      }),
    )

  it('says the list is the meal plan’s, which plan, and that the list is shared', async () => {
    holdPlan('p1')
    const page = await mount()
    const header = page.querySelector('[data-testid="grocery-plan-header"]')?.textContent ?? ''
    expect(header).toContain('From your meal plan')
    expect(header).toContain('5 days')
    expect(header).toContain('Open the plan')
    expect(header).toContain('shared with everyone using this demo')
  })

  it('when no browser holds the plan any more the list still renders, as from a previous plan', async () => {
    // Nothing in localStorage: the plan was cleared after it was confirmed, but its list is on the server.
    const page = await mount()

    const header = page.querySelector('[data-testid="grocery-plan-header"]')?.textContent ?? ''
    expect(header).toContain('From a previous meal plan')
    expect(header).not.toContain('From your meal plan')
    expect(header).not.toContain('Open the plan')
    expect(header).toContain('still yours to use and edit')
    expect(box(page, 'leek')).not.toBeNull() // every line is still there to tick
  })

  it('a different plan in this browser is not this list’s plan either', async () => {
    holdPlan('some-other-plan')
    const page = await mount()

    expect(page.querySelector('[data-testid="grocery-plan-header"]')?.textContent).toContain(
      'From a previous meal plan',
    )
  })

  it('marks a ticked line the plan now needs more of, keeping the tick', async () => {
    getGroceryList.mockResolvedValue({
      ...LIST,
      sections: [{ section: 'produce', items: [{ ...line('pear'), quantity_increased: true }] }],
    })

    const page = await mount()

    expect(page.querySelector('[data-testid="quantity-increased"]')?.textContent).toContain(
      'Quantity increased since you bought this',
    )
    expect(box(page, 'pear').checked).toBe(true)
  })

  it('marks a line that was bought but is no longer in the plan, and one new since confirming', async () => {
    getGroceryList.mockResolvedValue({
      ...LIST,
      sections: [
        {
          section: 'produce',
          items: [
            { ...line('pear'), dropped_from_plan: true, needed_for: [] },
            { ...line('leek'), new_since_confirm: true },
          ],
        },
      ],
    })

    const page = await mount()

    expect(page.querySelector('[data-testid="dropped-from-plan"]')?.textContent).toContain(
      'no longer in the plan',
    )
    expect(page.querySelector('[data-testid="new-since-confirm"]')?.textContent).toContain(
      'new since you confirmed',
    )
  })

  it('marks the rest of a partial purchase as that, and not as new', async () => {
    getGroceryList.mockResolvedValue({
      ...LIST,
      sections: [{ section: 'produce', items: [{ ...line('pear'), remainder: true }] }],
    })

    const page = await mount()

    expect(page.querySelector('[data-testid="remainder"]')?.textContent).toContain(
      'You bought some of this',
    )
    expect(page.querySelector('[data-testid="new-since-confirm"]')).toBeNull()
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
    expect(basket?.textContent).toContain('Pear')
    expect(mainNames(page).join('|')).toContain('Leek')
    expect(mainNames(page).join('|')).not.toContain('Pear')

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
              amount_text: '2 l',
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
    // The name and the amount are shown apart: the name is "Milk", the amount "2 l".
    const milk = [...page.querySelectorAll('li')].find((li) => li.textContent?.includes('Milk'))
    expect(milk?.textContent).toContain('Milk')
    expect(milk?.querySelector('[data-testid="line-amount"]')?.textContent).toBe('2 l')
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
    expect(page.textContent).toContain('Leek')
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

  it('says so when an undo leaves a line off because it was bought since', async () => {
    removeGroceryItems.mockResolvedValue({
      list: { ...LIST, sections: [{ ...LIST.sections[0]!, items: [LIST.sections[0]!.items[1]!] }] },
      removed: [removedLeek],
    })
    restoreGroceryItems.mockResolvedValue({ ...LIST, not_restored: ['leek'] })
    const page = await mount()

    await act(async () => button(page, 'Remove leek')?.click())
    await act(async () => button(page, 'Undo')?.click())

    expect(page.textContent).toContain(
      'leek is already in your pantry (you bought it), so it was not put back.',
    )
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

describe('remove bought items', () => {
  it('asks first, naming the count, and does nothing on cancel', async () => {
    const page = await mount()
    await act(async () => button(page, 'Remove bought items (1)')?.click())
    expect(page.querySelector('[data-testid="clear-completed"]')?.textContent).toContain(
      'Permanently remove the 1 bought item from the list?',
    )
    await act(async () => button(page, 'Cancel')?.click())
    expect(removeGroceryItems).not.toHaveBeenCalled()
    expect(button(page, 'Remove bought items (1)')).toBeDefined()
  })

  it('removes the bought items on confirm and offers the undo', async () => {
    const pear = LIST.sections[0]!.items[1]!
    removeGroceryItems.mockResolvedValue({
      list: { ...LIST, sections: [{ ...LIST.sections[0]!, items: [LIST.sections[0]!.items[0]!] }] },
      removed: [pear],
    })
    const page = await mount()
    await act(async () => button(page, 'Remove bought items (1)')?.click())
    await act(async () => button(page, 'Yes, remove 1')?.click())

    expect(removeGroceryItems).toHaveBeenCalledWith(9, { checkedOnly: true })
    expect(page.querySelector('[data-testid="undo-bar"]')?.textContent).toContain(
      'Removed 1 bought item.',
    )
    expect(page.querySelector('[data-testid="in-basket"]')).toBeNull()
  })
})

const PANTRY_RICE = {
  id: 1,
  name: 'pear',
  quantity: 2,
  unit: 'bag',
  category: 'fruit',
} as unknown as PantryItem

describe('suggestions from the pantry', () => {
  const SUGGESTIONS = [
    { name: 'cumin', reasons: [{ kind: 'low', text: 'running low: 14% left (6 g of 42 g)' }] },
    {
      name: 'cream',
      reasons: [
        { kind: 'low', text: 'running low: 8% left (20 ml of 250 ml)' },
        { kind: 'expiring', text: 'expires in 1 day' },
      ],
    },
  ]

  it('shows one line per item with every reason it has', async () => {
    getGrocerySuggestions.mockResolvedValue(SUGGESTIONS)
    const page = await mount()
    const panel = page.querySelector('[data-testid="grocery-suggestions"]')?.textContent ?? ''
    expect(panel).toContain('From your pantry (2)')
    expect(panel).toContain('running low: 14% left (6 g of 42 g)')
    expect(panel).toContain('running low: 8% left (20 ml of 250 ml) · expires in 1 day')
    expect(panel.match(/cream/g)?.length).toBe(1) // once, not once per reason
  })

  it('adds one to the list, and the panel is asked again', async () => {
    getGrocerySuggestions.mockResolvedValueOnce(SUGGESTIONS).mockResolvedValue([SUGGESTIONS[1]])
    addGroceryItem.mockResolvedValue(LIST)
    const page = await mount()
    const add = page
      .querySelectorAll('[data-testid="grocery-suggestions"] li')[0]
      ?.querySelector('button')
    await act(async () => add?.click())
    expect(addGroceryItem).toHaveBeenCalledWith('cumin', null, null)
    expect(page.querySelector('[data-testid="grocery-suggestions"]')?.textContent).not.toContain(
      'cumin',
    )
  })

  it('"Not now" is saved, for one item or for all of them', async () => {
    getGrocerySuggestions.mockResolvedValueOnce(SUGGESTIONS).mockResolvedValue([])
    const page = await mount()
    await act(async () => button(page, 'Not now: cumin')?.click())
    expect(dismissGrocerySuggestions).toHaveBeenCalledWith(['cumin'])
    expect(page.querySelector('[data-testid="grocery-suggestions"]')).toBeNull()

    getGrocerySuggestions.mockResolvedValueOnce(SUGGESTIONS)
    const again = await mount()
    await act(async () => button(again, 'Not now, any of them')?.click())
    expect(dismissGrocerySuggestions).toHaveBeenLastCalledWith(['cumin', 'cream'])
  })

  it('shows nothing at all when there is nothing to suggest', async () => {
    const page = await mount()
    expect(page.querySelector('[data-testid="grocery-suggestions"]')).toBeNull()
  })
})

describe('adding what was bought to the pantry', () => {
  const stockedList = (): GroceryListType => ({
    ...LIST,
    sections: [
      {
        ...LIST.sections[0]!,
        items: LIST.sections[0]!.items.map((i) =>
          i.name === 'pear' ? { ...i, stocked: true } : i,
        ),
      },
    ],
  })

  it('only a ticked line offers it, and the form is filled from the line and the pantry', async () => {
    getPantry.mockResolvedValue({ items: [PANTRY_RICE], count: 1 })
    const page = await mount()
    expect(button(page, 'Add leek to the pantry')).toBeUndefined() // not ticked: not bought
    await act(async () => button(page, 'Add pear to the pantry')?.click())

    expect(page.querySelector('[data-testid="stock-existing"]')?.textContent).toContain(
      'Your pantry has 2 bags of pear.',
    )
    expect(page.querySelector('[data-testid="stock-note"]')?.textContent).toContain(
      'counts pear in bag, so that unit is filled in',
    )
    expect(
      (page.querySelector('input[aria-label="Unit bought of pear"]') as HTMLInputElement).value,
    ).toBe('bag')
  })

  it('says a unit mismatch before sending, never converts, and sends only what the user settles', async () => {
    getPantry.mockResolvedValue({ items: [PANTRY_RICE], count: 1 })
    stockGroceryItems.mockResolvedValue({
      list: stockedList(),
      outcomes: [
        { name: 'pear', stored_name: 'pear', status: 'increased', quantity_after: 5, error: null },
      ],
      skipped: [],
    })
    const page = await mount()
    await act(async () => button(page, 'Add pear to the pantry')?.click())

    await setValue(page.querySelector('input[aria-label="Unit bought of pear"]'), 'g')
    expect(page.querySelector('[data-testid="stock-mismatch"]')?.textContent).toContain(
      'does not convert between them',
    )

    await setValue(page.querySelector('input[aria-label="Unit bought of pear"]'), 'bag')
    await setValue(page.querySelector('input[aria-label="Quantity bought of pear"]'), '3')
    expect(page.querySelector('[data-testid="stock-mismatch"]')).toBeNull()
    await act(async () => button(page, 'Add to pantry')?.click())

    expect(stockGroceryItems.mock.calls[0]?.[0]).toBe(9)
    expect(stockGroceryItems.mock.calls[0]?.[1]).toEqual([
      {
        name: 'pear',
        grocery_line: 'pear',
        quantity: 3,
        unit: 'bag',
        category: PANTRY_RICE.category,
        mode: 'add',
      },
    ])
    expect(page.textContent).toContain('in your pantry')
  })

  it('choosing Replace clears the warning and sends mode replace', async () => {
    getPantry.mockResolvedValue({ items: [PANTRY_RICE], count: 1 })
    stockGroceryItems.mockResolvedValue({
      list: stockedList(),
      outcomes: [
        { name: 'pear', stored_name: 'pear', status: 'replaced', quantity_after: 500, error: null },
      ],
      skipped: [],
    })
    const page = await mount()
    await act(async () => button(page, 'Add pear to the pantry')?.click())
    await setValue(page.querySelector('input[aria-label="Unit bought of pear"]'), 'g')
    expect(page.querySelector('[data-testid="stock-mismatch"]')).not.toBeNull()

    const select = page.querySelector(
      'select[aria-label="What to do with the pantry\'s pear"]',
    ) as HTMLSelectElement
    const set = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value')?.set
    await act(async () => {
      set?.call(select, 'replace')
      select.dispatchEvent(new Event('change', { bubbles: true }))
    })
    expect(page.querySelector('[data-testid="stock-mismatch"]')).toBeNull()
    await act(async () => button(page, 'Add to pantry')?.click())
    expect(stockGroceryItems.mock.calls[0]?.[1][0]).toMatchObject({ unit: 'g', mode: 'replace' })
  })

  it('shows the pantry’s own refusal in the form, and leaves the line to be offered again', async () => {
    stockGroceryItems.mockResolvedValue({
      list: LIST,
      outcomes: [
        {
          name: 'pear',
          stored_name: null,
          status: 'failed',
          quantity_after: null,
          error:
            'Your pantry counts pear in bag and this is g. Change the unit so they match, or choose Replace.',
        },
      ],
      skipped: [],
    })
    const page = await mount()
    await act(async () => button(page, 'Add pear to the pantry')?.click())
    await act(async () => button(page, 'Add to pantry')?.click())

    expect(page.querySelector('[data-testid="stock-form"] [role="alert"]')?.textContent).toContain(
      'Change the unit so they match',
    )
    expect(button(page, 'Add pear to the pantry')).toBeDefined()
  })

  it('a line with two measures that were never combined is not guessed at', async () => {
    const twoMeasures: GroceryListType = {
      ...LIST,
      sections: [
        {
          section: 'produce',
          items: [
            {
              ...LIST.sections[0]!.items[1]!,
              name: 'potato',
              quantities: [
                { quantity: 1, unit: 'cup' },
                { quantity: 200, unit: 'g' },
              ],
              quantity_text: 'potato - 200 g plus 1 cup',
              amount_text: '200 g plus 1 cup',
            },
          ],
        },
      ],
    }
    getGroceryList.mockResolvedValue(twoMeasures)
    const page = await mount()

    expect(page.querySelector('[data-testid="stock-all"]')).toBeNull() // not part of "add all"
    await act(async () => button(page, 'Add potato to the pantry')?.click())
    expect(page.querySelector('[data-testid="stock-note"]')?.textContent).toContain('two measures')
    expect(
      (page.querySelector('input[aria-label="Quantity bought of potato"]') as HTMLInputElement)
        .value,
    ).toBe('')
  })

  it('"Add all" asks first, naming what it will add, then writes them in one go', async () => {
    stockGroceryItems.mockResolvedValue({
      list: stockedList(),
      outcomes: [
        { name: 'pear', stored_name: 'pear', status: 'added', quantity_after: 2, error: null },
      ],
      skipped: [],
    })
    const page = await mount()
    await act(async () => button(page, 'Add 1 bought item to the pantry')?.click())
    expect(page.querySelector('[data-testid="stock-all"]')?.textContent).toContain(
      'Add to the pantry: 2 pears?',
    )
    expect(stockGroceryItems).not.toHaveBeenCalled()

    await act(async () => button(page, 'Yes, add 1')?.click())
    expect(stockGroceryItems).toHaveBeenCalledTimes(1)
    expect(page.querySelector('[data-testid="stock-message"]')?.textContent).toBe(
      'Added 1 item to the pantry, so it has left the basket.',
    )
  })

  it('the lines that were added leave the basket: the list the server answers with no longer has them', async () => {
    stockGroceryItems.mockResolvedValue({
      list: { ...LIST, sections: [{ ...LIST.sections[0]!, items: [line('leek')] }] },
      outcomes: [
        { name: 'pear', stored_name: 'pear', status: 'added', quantity_after: 2, error: null },
      ],
      skipped: [],
    })
    const page = await mount()
    expect(page.querySelector('[data-testid="in-basket"]')).not.toBeNull()

    await act(async () => button(page, 'Add 1 bought item to the pantry')?.click())
    await act(async () => button(page, 'Yes, add 1')?.click())

    expect(page.querySelector('[data-testid="in-basket"]')).toBeNull()
    expect(mainNames(page).join('|')).toContain('Leek')
    expect(page.textContent).not.toContain('Pear')
    // the confirmation stays on screen after the basket it was about has gone
    expect(page.querySelector('[data-testid="stock-message"]')?.textContent).toContain(
      'left the basket',
    )
  })

  it('"Add all" reports an item the pantry refused by name and reason', async () => {
    stockGroceryItems.mockResolvedValue({
      list: LIST,
      outcomes: [
        {
          name: 'pear',
          stored_name: null,
          status: 'failed',
          quantity_after: null,
          error: 'unit clash',
        },
      ],
      skipped: [],
    })
    const page = await mount()
    await act(async () => button(page, 'Add 1 bought item to the pantry')?.click())
    await act(async () => button(page, 'Yes, add 1')?.click())
    expect(page.querySelector('[data-testid="stock-message"]')?.textContent).toContain(
      '1 could not be added: pear (unit clash)',
    )
  })
})

describe('water and ice', () => {
  it('are in the data but not on the page: not as a line to buy, nor in the count', async () => {
    const water = {
      ...line('leek'),
      name: 'water',
      quantity_text: '2 cups water',
      checked: false,
      assumed_available: true,
    }
    getGroceryList.mockResolvedValue({
      ...LIST,
      sections: [
        { section: 'produce', items: [...LIST.sections.flatMap((s) => s.items), water] },
        { section: 'other', items: [{ ...water, name: 'ice' }] },
      ],
    })

    const page = await mount()

    expect(page.textContent).not.toMatch(/water|\bice\b/i)
    expect(box(page, 'leek')).not.toBeNull()
  })
})

describe('put a bought line back', () => {
  it('un-ticks the line and returns it to its section, leaving it on the list', async () => {
    const page = await mount()
    expect(mainNames(page).join('|')).not.toContain('Pear')
    setItemChecked.mockResolvedValue({
      ...LIST,
      sections: [
        {
          section: 'produce',
          items: LIST.sections.flatMap((s) => s.items).map((i) => ({ ...i, checked: false })),
        },
      ],
    })

    await act(async () => button(page, 'Put back')?.click())

    expect(setItemChecked).toHaveBeenCalledWith(9, 'pear', false)
    expect(removeGroceryItems).not.toHaveBeenCalled()
    expect(mainNames(page).join('|')).toContain('Pear')
    expect(box(page, 'pear').checked).toBe(false)
    expect(page.querySelector('[data-testid="in-basket"]')).toBeNull()
  })

  it('is a different control from removing the bought items, which says it is permanent', async () => {
    const page = await mount()

    const putBack = button(page, 'Put back')
    const removeAll = button(page, 'Remove bought items (1)')

    expect(putBack).toBeDefined()
    expect(removeAll).toBeDefined()
    expect(putBack?.textContent).not.toBe(removeAll?.textContent)
    expect(button(page, 'Clear completed (1)')).toBeUndefined()
    await act(async () => removeAll?.click())
    expect(page.querySelector('[data-testid="clear-completed"]')?.textContent).toContain(
      'Permanently',
    )
    // there is no bulk put back
    expect(
      [...page.querySelectorAll('button')].some((b) =>
        /put (them )?all back/i.test(b.textContent ?? ''),
      ),
    ).toBe(false)
  })

  it('is only offered for a line that is in the basket', async () => {
    const page = await mount()

    const rows = [...page.querySelectorAll('li')]
    const withPutBack = rows.filter((li) => li.textContent?.includes('Put back'))
    expect(withPutBack).toHaveLength(1)
    expect(withPutBack[0]?.textContent).toContain('Pear')
  })
})

describe('a name and its amount are shown apart', () => {
  it('shows the name on its own and the quantity and unit beside it, never joined into the name', async () => {
    getGroceryList.mockResolvedValue({
      ...LIST,
      sections: [
        {
          section: 'produce',
          items: [
            {
              ...line('leek'),
              name: 'avocado',
              quantities: [{ quantity: 5, unit: 'units' }],
              quantity_text: '5 units avocado',
              amount_text: '5 units',
              manual: true,
              checked: true,
            },
          ],
        },
      ],
    })

    const page = await mount()

    const row = [...page.querySelectorAll('li')].find((li) => li.textContent?.includes('Avocado'))
    expect(row?.querySelector('[data-testid="line-amount"]')?.textContent).toBe('5 units')
    const name = [...(row?.querySelectorAll('span') ?? [])].find((s) => s.textContent === 'Avocado')
    expect(name).toBeDefined()
    expect(row?.textContent).not.toContain('5 units of avocado')
    expect(row?.textContent).not.toContain('5 units avocado')
  })
})

describe('a line from a list not yet brought up to date', () => {
  it('shows the server’s whole line, never one worked out from the raw totals', async () => {
    getGroceryList.mockResolvedValue({
      ...LIST,
      sections: [
        {
          section: 'produce',
          items: [
            {
              ...line('leek'),
              name: 'potato',
              quantities: [
                { quantity: 100, unit: 'g' },
                { quantity: 0.375, unit: 'kg' },
              ],
              quantity_text: '475 g potato',
              amount_text: undefined,
              checked: false,
            },
          ],
        },
      ],
    })

    const page = await mount()

    const row = [...page.querySelectorAll('li')].find((li) => li.textContent?.includes('potato'))
    expect(row?.textContent).toContain('475 g potato')
    expect(row?.textContent).not.toContain('plus')
    expect(row?.querySelector('[data-testid="line-amount"]')).toBeNull()
  })
})
