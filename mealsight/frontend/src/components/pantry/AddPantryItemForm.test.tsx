import { act } from 'react'
import { createRoot } from 'react-dom/client'
import type { Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '@/api/client'
import { AddPantryItemForm } from '@/components/pantry/AddPantryItemForm'
import type { ConfirmItemInput } from '@/types/pantry'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root | undefined
let container: HTMLElement | undefined
afterEach(() => {
  if (root) act(() => root?.unmount())
  container?.remove()
  root = undefined
  container = undefined
})

function mount(onAdd: (item: ConfirmItemInput) => Promise<void>): HTMLElement {
  container = document.createElement('div')
  document.body.appendChild(container)
  root = createRoot(container)
  act(() => root?.render(<AddPantryItemForm onAdd={onAdd} />))
  return container
}

function setValue(el: Element | null, value: string): void {
  const input = el as HTMLInputElement | HTMLSelectElement
  const proto =
    input.tagName === 'SELECT' ? HTMLSelectElement.prototype : HTMLInputElement.prototype
  act(() => {
    Object.getOwnPropertyDescriptor(proto, 'value')?.set?.call(input, value)
    input.dispatchEvent(
      new Event(input.tagName === 'SELECT' ? 'change' : 'input', { bubbles: true }),
    )
  })
}

const submit = async (el: HTMLElement): Promise<void> => {
  const form = el.querySelector('form') as HTMLFormElement
  await act(async () => {
    form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
  })
}

describe('AddPantryItemForm', () => {
  it('is a real form, so Enter in a field submits it, and the category defaults to "from the name"', async () => {
    const onAdd = vi.fn(async (_item: ConfirmItemInput) => undefined)
    const el = mount(onAdd)
    setValue(el.querySelector('input[placeholder="e.g. flour"]'), 'ketchup')
    await submit(el)
    expect(onAdd).toHaveBeenCalledTimes(1)
    expect(onAdd.mock.calls[0]?.[0]).toMatchObject({
      name: 'ketchup',
      quantity: null,
      category: 'auto',
      mode: 'add',
    })
  })

  it('offers the shared expiry editor and sends a printed date', async () => {
    const onAdd = vi.fn(async (_item: ConfirmItemInput) => undefined)
    const el = mount(onAdd)
    setValue(el.querySelector('input[placeholder="e.g. flour"]'), 'yogurt')
    setValue(el.querySelector('[aria-label="Expiry source for new item"]'), 'printed')
    setValue(el.querySelector('input[type="date"]'), '2027-01-05')
    await submit(el)
    expect(onAdd.mock.calls[0]?.[0]).toMatchObject({ name: 'yogurt', expiry_date: '2027-01-05' })
  })

  it('will not submit a printed expiry with no date, and says so', async () => {
    const onAdd = vi.fn(async (_item: ConfirmItemInput) => undefined)
    const el = mount(onAdd)
    setValue(el.querySelector('input[placeholder="e.g. flour"]'), 'yogurt')
    setValue(el.querySelector('[aria-label="Expiry source for new item"]'), 'printed')
    await submit(el)
    expect(onAdd).not.toHaveBeenCalled()
    expect(el.querySelector('[role="alert"]')?.textContent).toMatch(/printed on the pack/)
  })

  it('shows why an item was refused instead of failing silently, and keeps what was typed', async () => {
    const onAdd = vi.fn(async () => {
      throw new ApiError(422, {
        code: 'invalid_item',
        message: 'That name does not contain an ingredient.',
        trace_id: null,
      })
    })
    const el = mount(onAdd)
    setValue(el.querySelector('input[placeholder="e.g. flour"]'), 'fresh')
    await submit(el)
    expect(el.querySelector('[role="alert"]')?.textContent).toBe(
      'That name does not contain an ingredient.',
    )
    expect((el.querySelector('input[placeholder="e.g. flour"]') as HTMLInputElement).value).toBe(
      'fresh',
    )
  })

  it('refuses a quantity of zero before sending anything', async () => {
    const onAdd = vi.fn(async (_item: ConfirmItemInput) => undefined)
    const el = mount(onAdd)
    setValue(el.querySelector('input[placeholder="e.g. flour"]'), 'rice')
    setValue(el.querySelector('input[type="number"]'), '0')
    await submit(el)
    expect(onAdd).not.toHaveBeenCalled()
    expect(el.querySelector('[role="alert"]')?.textContent).toMatch(/more than 0/)
  })
})
