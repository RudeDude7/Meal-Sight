import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, describe, expect, it } from 'vitest'

import { ExpiryEditor } from '@/components/pantry/ExpiryEditor'
import type { ExpiryDraft } from '@/lib/expiryDraft'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const hosts: HTMLElement[] = []
afterEach(() => hosts.splice(0).forEach((h) => h.remove()))

describe('the expiry source dropdown', () => {
  it('can shrink to the width of a 375px screen instead of overflowing its box', () => {
    const host = document.createElement('div')
    document.body.append(host)
    hosts.push(host)
    const draft = {
      mode: 'estimated',
      printed: '',
      made: '',
      durationValue: '',
      durationUnit: 'days',
    } as ExpiryDraft
    act(() =>
      createRoot(host).render(<ExpiryEditor draft={draft} onChange={() => undefined} label="x" />),
    )
    const select = host.querySelector('select') as HTMLSelectElement
    expect(select.className).toContain('max-w-full')
    expect(select.closest('label')?.className).toContain('min-w-0')
  })
})
