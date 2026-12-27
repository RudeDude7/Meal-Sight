import { act } from 'react'
import { createRoot } from 'react-dom/client'
import type { Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { DietFields } from '@/components/profile/BrowserProfileFields'
import { EMPTY_PROFILE } from '@/lib/browserProfile'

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

function mount(onChange = vi.fn()): HTMLElement {
  container = document.createElement('div')
  document.body.appendChild(container)
  root = createRoot(container)
  act(() => root?.render(<DietFields value={{ ...EMPTY_PROFILE }} onChange={onChange} />))
  return container
}

const box = (host: HTMLElement): HTMLInputElement =>
  host.querySelector('input[aria-label="Add a disliked ingredient"]') as HTMLInputElement

describe('the Profile "ingredients you dislike" box', () => {
  it('keeps a half-typed ingredient when the page is left and come back to', () => {
    const first = mount()
    act(() => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set?.call(
        box(first),
        'cilant',
      )
      box(first).dispatchEvent(new Event('input', { bubbles: true }))
    })
    act(() => root?.unmount())
    container?.remove()

    expect(box(mount()).value).toBe('cilant')
  })
})
