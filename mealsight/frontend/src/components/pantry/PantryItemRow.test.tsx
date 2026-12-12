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
  it('says "quantity unknown" for a row vision could not count, instead of a blank', () => {
    const el = mount(row({ ...ITEM, quantity: null, unit: null }))
    expect(el.textContent).toContain('quantity unknown')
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
