import { act } from 'react'
import { createRoot } from 'react-dom/client'
import type { Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { AddGroceryItemForm } from '@/components/grocery/AddGroceryItemForm'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root | undefined
let container: HTMLElement | undefined
beforeEach(() => sessionStorage.clear())
afterEach(() => {
  if (root) act(() => root?.unmount())
  container?.remove()
  root = undefined
  container = undefined
})

function mount(onAdd = vi.fn().mockResolvedValue(undefined)): HTMLElement {
  container = document.createElement('div')
  document.body.appendChild(container)
  root = createRoot(container)
  act(() => root?.render(<AddGroceryItemForm onAdd={onAdd} />))
  return container
}

function leave(): void {
  act(() => root?.unmount())
  container?.remove()
}

function type(host: HTMLElement, label: string, value: string): void {
  const input = host.querySelector(`input[aria-label="${label}"]`) as HTMLInputElement
  act(() => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set?.call(input, value)
    input.dispatchEvent(new Event('input', { bubbles: true }))
  })
}

const value = (host: HTMLElement, label: string): string =>
  (host.querySelector(`input[aria-label="${label}"]`) as HTMLInputElement).value

describe('the Grocery add-item form', () => {
  it('keeps a half-typed item when the page is left and come back to', () => {
    // Found 2026-12-27: Grocery and Profile lost half-typed input on navigation; Pantry's add form did not.
    const first = mount()
    type(first, 'Item to add', 'smoked paprika')
    type(first, 'Quantity to add', '2')
    leave()

    const back = mount()

    expect(value(back, 'Item to add')).toBe('smoked paprika')
    expect(value(back, 'Quantity to add')).toBe('2')
  })

  it('forgets it once the item is added, so the next visit starts empty', async () => {
    const onAdd = vi.fn().mockResolvedValue(undefined)
    const host = mount(onAdd)
    type(host, 'Item to add', 'milk')
    await act(async () => {
      host
        .querySelector('form')
        ?.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
    })
    expect(onAdd).toHaveBeenCalledWith('milk', null, null)
    leave()

    expect(value(mount(), 'Item to add')).toBe('')
  })
})
