import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, describe, expect, it } from 'vitest'

import { MethodNote } from '@/components/recipe/MethodNote'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const hosts: HTMLElement[] = []
afterEach(() => hosts.splice(0).forEach((h) => h.remove()))
function render(base: number | null, cooking: number | null): string {
  const host = document.createElement('div')
  document.body.append(host)
  hosts.push(host)
  act(() => createRoot(host).render(<MethodNote base={base} cooking={cooking} />))
  return host.textContent ?? ''
}

describe('the note above the steps', () => {
  it('says the method is written for the base servings, and gives the number', () => {
    const text = render(4, 1)
    expect(text).toContain('The method is written for 4 servings.')
    expect(text).toContain('The amounts above are for 1')
  })
  it('says nothing when the servings are the recipe’s own', () => {
    expect(render(4, 4)).toBe('')
  })
  it('says nothing when a number is unknown', () => {
    expect(render(null, 2)).toBe('')
  })
})
