import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { describe, expect, it } from 'vitest'

import { EmptyState } from '@/components/primitives/EmptyState'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

function render(element: React.ReactElement): HTMLElement {
  const host = document.createElement('div')
  document.body.append(host)
  act(() => createRoot(host).render(element))
  return host
}

describe('EmptyState', () => {
  it('is just the line when it has no illustration', () => {
    const host = render(<EmptyState message="Not enough history yet." />)
    expect(host.querySelector('img')).toBeNull()
    expect(host.textContent).toBe('Not enough history yet.')
  })

  it('keeps an illustration where one is given', () => {
    expect(
      render(<EmptyState illustration="fridge" message="Empty." />).querySelector('img'),
    ).not.toBeNull()
  })
})
