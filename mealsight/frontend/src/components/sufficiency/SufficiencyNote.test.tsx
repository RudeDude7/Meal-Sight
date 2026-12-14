import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, describe, expect, it } from 'vitest'

import { SufficiencyNote } from '@/components/sufficiency/SufficiencyNote'
import type { LineCheck, Sufficiency } from '@/types/sufficiency'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const hosts: HTMLElement[] = []
function render(value: Sufficiency | null | undefined): HTMLElement {
  const host = document.createElement('div')
  document.body.append(host)
  hosts.push(host)
  act(() => createRoot(host).render(<SufficiencyNote sufficiency={value} />))
  return host
}
afterEach(() => hosts.splice(0).forEach((h) => h.remove()))

const shortEggs: LineCheck = {
  name: 'Eggs',
  importance: 'critical',
  status: 'short',
  need: 3,
  have: 1,
  unit: null,
  note: 'Eggs: have 1 of 3',
}
const unchecked = (name: string, note: string): LineCheck => ({
  name,
  importance: 'important',
  status: 'not_checked',
  need: null,
  have: null,
  unit: null,
  note,
})

describe('SufficiencyNote', () => {
  it('claims nothing when nothing was checked', () => {
    expect(render(null).querySelector('[data-testid="sufficiency"]')).toBeNull()
    expect(render(undefined).querySelector('[data-testid="sufficiency"]')).toBeNull()
    expect(
      render({
        servings: 2,
        checked_count: 0,
        not_checked_count: 0,
        short: [],
        not_checked: [],
      }).querySelector('[data-testid="sufficiency"]'),
    ).toBeNull()
  })

  it('lists a short line in the backend’s own words and marks a main ingredient', () => {
    const host = render({
      servings: 4,
      checked_count: 1,
      not_checked_count: 0,
      short: [shortEggs],
      not_checked: [],
    })
    expect(host.querySelector('[data-testid="sufficiency-short"]')?.textContent).toContain(
      'Eggs: have 1 of 3 (a main ingredient)',
    )
  })

  it('never blocks: it says "may be short", not "cannot cook"', () => {
    const host = render({
      servings: 4,
      checked_count: 1,
      not_checked_count: 0,
      short: [shortEggs],
      not_checked: [],
    })
    expect(host.textContent).toContain('may be short')
    expect(host.textContent).not.toMatch(/cannot|can’t|can't|blocked|not enough to cook/i)
  })

  it('says how many lines were not checked, and why, so an unchecked line is never read as enough', () => {
    const host = render({
      servings: 4,
      checked_count: 2,
      not_checked_count: 3,
      short: [],
      not_checked: [
        unchecked('Flour', 'the pantry holds it as 1 bag with no amount entered'),
        unchecked('Salt', 'the recipe gives no amount'),
        unchecked('Oil', 'the pantry holds it as 1 bottle with no amount entered'),
      ],
    })
    const note = host.querySelector('[data-testid="sufficiency-not-checked"]')
    expect(note?.textContent).toContain('Quantities not checked for 3 of 5 lines you have.')
    expect(note?.textContent).toContain(
      'Flour: the pantry holds it as 1 bag with no amount entered',
    )
    expect(host.querySelector('[data-testid="sufficiency-all-checked"]')).toBeNull()
  })

  it('only says "enough" when every line really was checked', () => {
    const all = render({
      servings: 2,
      checked_count: 4,
      not_checked_count: 0,
      short: [],
      not_checked: [],
    })
    expect(all.querySelector('[data-testid="sufficiency-all-checked"]')?.textContent).toBe(
      'Quantities checked for all 4 lines you have: enough.',
    )
    const partial = render({
      servings: 2,
      checked_count: 3,
      not_checked_count: 1,
      short: [],
      not_checked: [unchecked('Salt', 'the recipe gives no amount')],
    })
    expect(partial.querySelector('[data-testid="sufficiency-all-checked"]')).toBeNull()
  })
})
