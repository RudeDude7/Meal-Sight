import { act } from 'react'
import { createRoot } from 'react-dom/client'
import type { Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '@/api/client'
import { CurrentDateTime } from '@/components/pantry/CurrentDateTime'
import { PantryItemRow } from '@/components/pantry/PantryItemRow'
import type { PantryEditChanges, PantryItem } from '@/types/pantry'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const ITEM: PantryItem = {
  id: 7,
  name: 'meat look like ham or pork',
  quantity: 1,
  unit: 'pack',
  category: 'other',
  freshness_status: 'fresh',
  estimated_shelf_days: 7,
  days_remaining: 5,
  added_date: '2026-12-10 12:00:00',
  last_seen_date: '2026-12-12 12:00:00',
  source: 'photo',
  expiry_date: '2026-12-17',
  expiry_source: 'estimated',
  manufactured_date: null,
  duration_value: null,
  duration_unit: null,
}

let root: Root | undefined
let container: HTMLElement | undefined
afterEach(() => {
  if (root) act(() => root?.unmount())
  container?.remove()
  root = undefined
  container = undefined
})

function mount(ui: React.ReactElement): HTMLElement {
  container = document.createElement('div')
  document.body.appendChild(container)
  root = createRoot(container)
  act(() => root?.render(ui))
  return container
}

const noop = vi.fn(async () => undefined)
function row(
  item: PantryItem,
  overrides: Partial<React.ComponentProps<typeof PantryItemRow>> = {},
): React.ReactElement {
  return (
    <PantryItemRow
      item={item}
      expiring={undefined}
      selected={false}
      onSelectedChange={vi.fn()}
      onEdit={noop}
      onRemove={noop}
      onWaste={noop}
      {...overrides}
    />
  )
}

const button = (el: HTMLElement, label: string): HTMLButtonElement => {
  const found = [...el.querySelectorAll('button')].find((b) => b.textContent?.trim() === label)
  if (!found) throw new Error(`no "${label}" button in: ${el.textContent}`)
  return found as HTMLButtonElement
}

function type(el: HTMLElement, label: string, value: string): void {
  const input = el.querySelector(`[aria-label="${label}"]`) as HTMLInputElement | HTMLSelectElement
  const proto =
    input instanceof HTMLSelectElement ? HTMLSelectElement.prototype : HTMLInputElement.prototype
  const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set
  act(() => {
    setter?.call(input, value)
    input.dispatchEvent(
      new Event(input instanceof HTMLSelectElement ? 'change' : 'input', { bubbles: true }),
    )
  })
}

describe('PantryItemRow', () => {
  it('shows what is left and no container count for containers of different sizes, and says how to fix it', () => {
    const mixed = {
      ...ITEM,
      quantity: 3,
      unit: 'bag',
      quantity_text: null,
      package_amount: 833.33,
      package_unit: 'g' as const,
      remaining_amount: 2468.76,
      fullness: 0.99,
      sizes_differ: true,
    }
    const el = mount(row(mixed))
    expect(el.textContent).toContain('left')
    expect(el.textContent).not.toContain('3 bag')
    expect(el.textContent).not.toContain('×')
    act(() => button(el, 'Edit').click())
    expect(el.textContent).toContain('different sizes')
    expect(el.textContent).toContain('Enter the real size')
  })

  it('sends the size again when the user types it, even if it is the same number, to clear the flag', () => {
    const onEdit = vi.fn(() => Promise.resolve())
    const mixed = {
      ...ITEM,
      quantity: 2,
      unit: 'bag',
      package_amount: 750,
      package_unit: 'g' as const,
      remaining_amount: 1500,
      fullness: 1,
      sizes_differ: true,
    }
    const el = mount(row(mixed, { onEdit }))
    act(() => button(el, 'Edit').click())
    type(el, `Amount for ${mixed.name}`, '700') // retyped, as a keyboard would, ending on the same number
    type(el, `Amount for ${mixed.name}`, '750')
    act(() => button(el, 'Save').click())
    expect(onEdit).toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({ package_amount: 750, package_amount_unit: 'g' }),
    )
  })

  it('fills in "Left now" as containers x size, says it is the total and in which unit, and sends nothing for it', async () => {
    const onEdit = vi.fn(async (_item: PantryItem, _changes: PantryEditChanges) => undefined)
    const chicken: PantryItem = { ...ITEM, name: 'chicken', quantity: 2, unit: 'pieces' }
    const el = mount(row(chicken, { onEdit }))
    act(() => button(el, 'Edit').click())
    type(el, 'Amount for chicken', '250')

    const left = el.querySelector('[aria-label="Amount left for chicken"]') as HTMLInputElement
    expect(left.value).toBe('500') // 2 x 250 g, never asked for
    expect(el.textContent).toContain('Left now, in total (g)')
    expect(el.textContent).toContain('All 2 together, not each.')
    expect(el.textContent).toContain('Filled in as 2 × 250 g')
    await act(async () => button(el, 'Save').click())
    expect(onEdit).toHaveBeenCalledTimes(1)
    const sent = onEdit.mock.calls[0]?.[1] as PantryEditChanges
    expect(sent.package_amount).toBe(250)
    expect(sent).not.toHaveProperty('remaining_amount') // the server defaults it to the full total
  })

  it('follows the size and the unit until the person types a left amount, then stops following', () => {
    const chicken: PantryItem = { ...ITEM, name: 'chicken', quantity: 2, unit: 'pieces' }
    const el = mount(row(chicken))
    act(() => button(el, 'Edit').click())
    type(el, 'Amount for chicken', '250')
    type(el, 'Amount unit for chicken', 'ml')
    const left = (): string =>
      (el.querySelector('[aria-label="Amount left for chicken"]') as HTMLInputElement).value
    expect(left()).toBe('500')
    expect(el.textContent).toContain('Left now, in total (ml)')

    type(el, 'Amount left for chicken', '300')
    type(el, 'Amount for chicken', '400')
    expect(left()).toBe('300')
  })

  it('says "quantity unknown" for a row vision could not count, instead of a blank', () => {
    const el = mount(row({ ...ITEM, quantity: null, unit: null }))
    expect(el.textContent).toContain('quantity unknown')
  })

  it('shows the name exactly as typed, accents and all, and edits that text', () => {
    const el = mount(row({ ...ITEM, name: 'cr me br l e', display_name: 'crème brûlée' }))
    expect(el.textContent).toContain('crème brûlée')
    expect(el.textContent).not.toContain('cr me br l e')
    act(() => button(el, 'Edit').click())
    const input = el.querySelector('[aria-label="Name for crème brûlée"]') as HTMLInputElement
    expect(input.value).toBe('crème brûlée')
  })

  it('removes a row with no quantity like any other', async () => {
    const onRemove = vi.fn(async () => undefined)
    const el = mount(row({ ...ITEM, quantity: null }, { onRemove }))
    act(() => button(el, 'Remove').click())
    await act(async () => button(el, 'Yes, remove').click())
    expect(onRemove).toHaveBeenCalledWith(expect.objectContaining({ id: 7 }))
  })

  it('reports a selection change from its checkbox', () => {
    const onSelectedChange = vi.fn()
    const el = mount(row(ITEM, { onSelectedChange }))
    const box = el.querySelector(`[aria-label="Select ${ITEM.name}"]`) as HTMLInputElement
    act(() => box.click())
    expect(onSelectedChange).toHaveBeenCalledWith(expect.objectContaining({ id: 7 }), true)
  })

  it('edits every field and sends only what changed', async () => {
    const onEdit = vi.fn(async (_item: PantryItem, _changes: PantryEditChanges) => undefined)
    const el = mount(row(ITEM, { onEdit }))
    act(() => button(el, 'Edit').click())
    type(el, `Name for ${ITEM.name}`, 'pork')
    type(el, `Quantity for ${ITEM.name}`, '2')
    type(el, `Category for ${ITEM.name}`, 'protein')
    await act(async () => button(el, 'Save').click())
    expect(onEdit).toHaveBeenCalledTimes(1)
    expect(onEdit.mock.calls[0]?.[1]).toEqual({ name: 'pork', quantity: 2, category: 'protein' })
  })

  it('lets a blank quantity mean "unknown"', async () => {
    const onEdit = vi.fn(async (_item: PantryItem, _changes: PantryEditChanges) => undefined)
    const el = mount(row(ITEM, { onEdit }))
    act(() => button(el, 'Edit').click())
    type(el, `Quantity for ${ITEM.name}`, '')
    await act(async () => button(el, 'Save').click())
    expect(onEdit.mock.calls[0]?.[1]).toEqual({ quantity: null })
  })

  it('does not call the server when nothing changed', async () => {
    const onEdit = vi.fn(async () => undefined)
    const el = mount(row(ITEM, { onEdit }))
    act(() => button(el, 'Edit').click())
    await act(async () => button(el, 'Save').click())
    expect(onEdit).not.toHaveBeenCalled()
    expect(el.querySelector('[aria-label^="Name for"]')).toBeNull()
  })

  it('shows the server message when an edit is refused, and stays in edit mode', async () => {
    const onEdit = vi.fn(async () => {
      throw new ApiError(409, {
        code: 'conflict',
        message: 'Change the unit so they match, then rename.',
        trace_id: null,
      })
    })
    const el = mount(row(ITEM, { onEdit }))
    act(() => button(el, 'Edit').click())
    type(el, `Name for ${ITEM.name}`, 'pork')
    await act(async () => button(el, 'Save').click())
    expect(el.textContent).toContain('Change the unit so they match, then rename.')
    expect(el.querySelector(`[aria-label="Name for ${ITEM.name}"]`)).not.toBeNull()
  })

  it('rejects a zero or negative quantity before asking the server', async () => {
    const onEdit = vi.fn(async () => undefined)
    const el = mount(row(ITEM, { onEdit }))
    act(() => button(el, 'Edit').click())
    type(el, `Quantity for ${ITEM.name}`, '0')
    await act(async () => button(el, 'Save').click())
    expect(onEdit).not.toHaveBeenCalled()
    expect(el.textContent).toContain('Quantity must be more than 0')
  })
})

describe('CurrentDateTime', () => {
  it('shows the date, time and zone in Plex Mono', () => {
    const el = mount(<CurrentDateTime />)
    const text = el.querySelector('[data-testid="current-datetime"]')
    expect(text?.className).toContain('font-mono')
    expect(text?.textContent).toMatch(/\d{4} · \d{2}:\d{2}/)
    expect(el.querySelector('time')?.getAttribute('datetime')).toMatch(/^\d{4}-\d{2}-\d{2}T/)
  })
})

describe('expiry display', () => {
  const printed: PantryItem = {
    ...ITEM,
    expiry_source: 'printed',
    expiry_date: '2026-12-14',
    days_remaining: 2,
  }

  it('shows an estimate as a guess and a printed date as the pack’s date, visibly differently', () => {
    const estimated = mount(row(ITEM))
    const line = estimated.querySelector('[data-testid="expiry-line"]')
    expect(line?.getAttribute('data-expiry-source')).toBe('estimated')
    expect(line?.textContent).toBe('~5d left (estimated)')
    // The explanation is a hover hint on a live estimate, not a second line on every row.
    expect(line?.getAttribute('title')).toContain('Estimated Dec 17, 2026')
    expect(estimated.textContent).not.toContain('Estimated Dec 17, 2026')
    expect(estimated.textContent).not.toContain('date on pack')
    act(() => root?.unmount())
    container?.remove()

    const el = mount(row(printed))
    const printedLine = el.querySelector('[data-testid="expiry-line"]')
    expect(printedLine?.getAttribute('data-expiry-source')).toBe('printed')
    expect(printedLine?.textContent).toBe('Expires Dec 14, 2026 · 2d left')
    expect(el.textContent).toContain('date on pack')
    expect(el.textContent).not.toContain('estimated')
  })

  it('shows a derived date with the two facts it was worked out from', () => {
    const el = mount(
      row({
        ...ITEM,
        expiry_source: 'derived',
        expiry_date: '2027-05-01',
        days_remaining: 140,
        manufactured_date: '2026-11-01',
        duration_value: 6,
        duration_unit: 'months',
      }),
    )
    expect(el.textContent).toContain('Expires May 1, 2027 · 140d left')
    expect(el.textContent).toContain('Made Nov 1, 2026, lasts 6 months')
    expect(el.textContent).toContain('from made date')
  })
})

describe('expired items', () => {
  const expired: PantryItem = { ...ITEM, days_remaining: -3, expiry_date: '2026-12-09' }

  it('throws out in one click: no confirmation step', async () => {
    const onWaste = vi.fn(async () => undefined)
    const el = mount(row(expired, { onWaste }))
    expect(el.textContent).toContain('expired')
    await act(async () => button(el, 'Throw out').click())
    expect(onWaste).toHaveBeenCalledTimes(1)
    expect(onWaste).toHaveBeenCalledWith(expect.objectContaining({ id: 7 }))
  })

  it('says why an expired estimate and an expired printed date are expired', () => {
    const estimate = mount(row(expired))
    expect(estimate.textContent).toContain('~3d overdue (estimated)')
    expect(estimate.textContent).toContain('Estimated Dec 9, 2026, from a typical shelf life')
    act(() => root?.unmount())
    container?.remove()
    const printed = mount(row({ ...expired, expiry_source: 'printed', expiry_date: '2026-12-09' }))
    expect(printed.textContent).toContain('Expired Dec 9, 2026 · 3d overdue')
  })

  it('has no throw out button on an item that is not expired', () => {
    const el = mount(row(ITEM))
    expect([...el.querySelectorAll('button')].some((b) => b.textContent === 'Throw out')).toBe(
      false,
    )
  })
})

describe('editing the expiry', () => {
  it('records the date printed on the pack', async () => {
    const onEdit = vi.fn(async (_item: PantryItem, _changes: PantryEditChanges) => undefined)
    const el = mount(row(ITEM, { onEdit }))
    act(() => button(el, 'Edit').click())
    type(el, `Expiry source for ${ITEM.name}`, 'printed')
    type(el, `Expiry date for ${ITEM.name}`, '2026-12-14')
    await act(async () => button(el, 'Save').click())
    expect(onEdit.mock.calls[0]?.[1]).toEqual({ expiry_date: '2026-12-14' })
  })

  it('records a manufacture date and how long it lasts', async () => {
    const onEdit = vi.fn(async (_item: PantryItem, _changes: PantryEditChanges) => undefined)
    const el = mount(row(ITEM, { onEdit }))
    act(() => button(el, 'Edit').click())
    type(el, `Expiry source for ${ITEM.name}`, 'derived')
    type(el, `Manufacture date for ${ITEM.name}`, '2026-11-01')
    type(el, `Duration for ${ITEM.name}`, '6')
    type(el, `Duration unit for ${ITEM.name}`, 'months')
    await act(async () => button(el, 'Save').click())
    expect(onEdit.mock.calls[0]?.[1]).toEqual({
      manufactured_date: '2026-11-01',
      duration_value: 6,
      duration_unit: 'months',
    })
  })

  it('goes back to the estimate by clearing the date', async () => {
    const onEdit = vi.fn(async (_item: PantryItem, _changes: PantryEditChanges) => undefined)
    const printed: PantryItem = { ...ITEM, expiry_source: 'printed', expiry_date: '2026-12-14' }
    const el = mount(row(printed, { onEdit }))
    act(() => button(el, 'Edit').click())
    type(el, `Expiry source for ${ITEM.name}`, 'estimated')
    await act(async () => button(el, 'Save').click())
    expect(onEdit.mock.calls[0]?.[1]).toEqual({ expiry_date: null })
  })

  it('asks for the date instead of sending an empty one', async () => {
    const onEdit = vi.fn(async () => undefined)
    const el = mount(row(ITEM, { onEdit }))
    act(() => button(el, 'Edit').click())
    type(el, `Expiry source for ${ITEM.name}`, 'printed')
    await act(async () => button(el, 'Save').click())
    expect(onEdit).not.toHaveBeenCalled()
    expect(el.textContent).toContain('Enter the expiry date printed on the pack')
  })
})

describe('recipes that use it', () => {
  const soon = {
    name: 'meat look like ham or pork',
    quantity: 1,
    unit: 'pack',
    days_remaining: 2,
    suggested_action: 'Use it soon.',
  }
  const has = (el: HTMLElement) => el.querySelector('[data-testid="recipes-using-toggle"]') !== null

  it('is offered on an item that is expiring soon', () => {
    const el = mount(row({ ...ITEM, days_remaining: 2 }, { expiring: soon }))
    expect(has(el)).toBe(true)
  })

  it('is not offered on an expired item, which is thrown out, not cooked', () => {
    const el = mount(
      row({ ...ITEM, days_remaining: -1 }, { expiring: { ...soon, days_remaining: -1 } }),
    )
    expect(has(el)).toBe(false)
  })

  it('is not offered on an item that is not expiring', () => {
    const el = mount(row({ ...ITEM, days_remaining: 20 }))
    expect(has(el)).toBe(false)
  })
})
