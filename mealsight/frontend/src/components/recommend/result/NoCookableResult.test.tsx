import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { NoCookableResult } from '@/components/recommend/result/NoCookableResult'
import type { RecommendationResult } from '@/types/recommendation'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
vi.mock('@/lib/useDislikedNames', () => ({ useDislikedNames: () => new Set<string>() }))
vi.mock('@/components/recommend/result/WhatIfExplorer', () => ({
  WhatIfExplorer: () => <div data-testid="what-if">what if</div>,
}))

const hosts: HTMLElement[] = []
afterEach(() => hosts.splice(0).forEach((h) => h.remove()))

function render(result: RecommendationResult): HTMLElement {
  const host = document.createElement('div')
  document.body.append(host)
  hosts.push(host)
  act(() =>
    createRoot(host).render(
      <MemoryRouter>
        <NoCookableResult result={result} />
      </MemoryRouter>,
    ),
  )
  return host
}

const items = Array.from({ length: 30 }, (_, i) => ({
  name: `thing ${i}`,
  importance: 'important',
}))
const base = {
  top_recommendation: { available: false, explanation: 'None of the top candidates are cookable.' },
  closest_recipe: { recipe_id: 'r 1', name: 'Baingan Bharta', match_score: 0.4 },
  grocery_list: { sections: [{ section: 'pantry', items }] },
  explore: { shortlist: 3 },
  pantry_count: 12,
  assumed_staples: ['olive oil'],
} as unknown as RecommendationResult

describe('a result that found a closest recipe', () => {
  it('names it as a link that opens it, and does not announce that nothing matched', () => {
    const page = render(base)
    const link = page.querySelector('[data-testid="closest-recipe-link"]')
    expect(link?.getAttribute('href')).toBe('/recipe/r%201')
    expect(link?.textContent).toBe('Baingan Bharta')
    expect(page.textContent).not.toMatch(/no match/i)
    expect(page.textContent).toContain('not cookable yet')
  })

  it('says to check the salt, pepper or oil it counted as on hand', () => {
    expect(render(base).querySelector('[data-testid="check-you-have"]')?.textContent).toContain(
      'olive oil',
    )
  })

  it('keeps the what-if and the list open when the pantry has things in it', () => {
    const page = render(base)
    expect(page.querySelector('[data-testid="what-if"]')).not.toBeNull()
    expect(
      (page.querySelector('[data-testid="what-it-would-take"]') as HTMLDetailsElement).open,
    ).toBe(true)
  })
})

describe('with an empty pantry', () => {
  const empty = { ...base, pantry_count: 0 } as RecommendationResult

  it('names the empty pantry as the reason', () => {
    expect(
      render(empty).querySelector('[data-testid="empty-pantry-reason"]')?.textContent,
    ).toContain('Your pantry is empty')
  })

  it('hides the long ingredient list and the what-if behind it', () => {
    const page = render(empty)
    const list = page.querySelector('[data-testid="what-it-would-take"]') as HTMLDetailsElement
    expect(list.open).toBe(false)
    expect(list.querySelector('summary')?.textContent).toContain('needs (30)')
    expect(page.querySelector('[data-testid="what-if"]')).toBeNull()
    expect(page.textContent).not.toContain('None of the top candidates')
  })
})

describe('a run that found nothing at all', () => {
  it('says so, plainly', () => {
    const none = { ...base, closest_recipe: undefined } as RecommendationResult
    const page = render(none)
    expect(page.querySelector('[data-testid="closest-recipe"]')).toBeNull()
    expect(page.textContent).toContain('no match')
  })
})
