import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it } from 'vitest'

import { FromYourPhoto } from '@/components/recommend/result/FromYourPhoto'
import type { RecommendationResult } from '@/types/recommendation'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const hosts: HTMLElement[] = []
afterEach(() => hosts.splice(0).forEach((h) => h.remove()))

function render(result: RecommendationResult): HTMLElement {
  const host = document.createElement('div')
  document.body.append(host)
  hosts.push(host)
  act(() =>
    createRoot(host).render(
      <MemoryRouter>
        <FromYourPhoto result={result} />
      </MemoryRouter>,
    ),
  )
  return host
}

const base: RecommendationResult = {
  cookable_count: 0,
  pantry_count: 2,
  pantry_update: {
    identified_count: 3,
    added_count: 2,
    updated_count: 1,
    added_names: ['lettuce', 'milk'],
    updated_names: ['tomato'],
    pantry_before_count: 0,
    added: [
      { name: 'lettuce', quantity: 2, unit: 'package', text: '2 packages' },
      { name: 'milk', quantity: null, unit: null },
    ],
    updated: [
      {
        name: 'tomato',
        before: 2,
        after: 5,
        unit: 'count',
        before_text: '2 count',
        after_text: '5 count',
      },
    ],
  },
}

describe('From your photo', () => {
  it('says the pantry was empty, how many items the photo was read as, and lists each addition', () => {
    const page = render(base)
    expect(page.querySelector('[data-testid="photo-summary"]')?.textContent).toContain(
      'Your pantry was empty before this photo. The photo was read as 3 items.',
    )
    const added = page.querySelector('[data-testid="photo-added"]')?.textContent ?? ''
    expect(added).toContain('lettuce')
    expect(added).toContain('2 packages')
    expect(added).toContain('amount not read')
    expect(page.querySelector('[data-testid="photo-updated"]')?.textContent).toContain(
      '2 count → 5 count',
    )
  })

  it('says how many items the pantry held when it was not empty', () => {
    const page = render({
      ...base,
      pantry_update: { ...base.pantry_update!, pantry_before_count: 40 },
    })
    expect(page.textContent).toContain('Your pantry held 40 items before this photo.')
  })

  it('has a real link to the Pantry page', () => {
    const page = render(base)
    expect(page.querySelector('[data-testid="photo-pantry-link"]')?.getAttribute('href')).toBe(
      '/pantry',
    )
  })

  it('adds the cupboard prompt after a thin photo and not otherwise', () => {
    expect(render(base).querySelector('[data-testid="cupboard-prompt"]')).not.toBeNull()
    const stocked = render({ ...base, pantry_count: 80 })
    expect(stocked.querySelector('[data-testid="cupboard-prompt"]')).toBeNull()
  })

  it('shows nothing when the run read no photo', () => {
    expect(render({ pantry_update: null }).textContent).toBe('')
  })
})
