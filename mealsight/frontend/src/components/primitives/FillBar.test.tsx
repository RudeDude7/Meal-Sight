import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { describe, expect, it } from 'vitest'

import { FillBar } from '@/components/primitives/FillBar'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

function render(value: number): HTMLElement {
  const host = document.createElement('div')
  document.body.append(host)
  act(() =>
    createRoot(host).render(<FillBar value={value} tone="positive" label="322 g left of 450 g" />),
  )
  return host
}

describe('FillBar', () => {
  it('is a labelled meter at the right percentage', () => {
    const meter = render(322 / 450).querySelector('[role="meter"]')
    expect(meter?.getAttribute('aria-valuenow')).toBe('72')
    expect(meter?.getAttribute('aria-label')).toBe('322 g left of 450 g')
    expect((meter?.firstElementChild as HTMLElement).style.width).toBe('72%')
  })

  it('never draws outside the track', () => {
    expect(render(1.4).querySelector('[role="meter"]')?.getAttribute('aria-valuenow')).toBe('100')
    expect(render(-0.2).querySelector('[role="meter"]')?.getAttribute('aria-valuenow')).toBe('0')
  })
})
