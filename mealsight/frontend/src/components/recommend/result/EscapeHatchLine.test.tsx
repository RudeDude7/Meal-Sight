import { act } from 'react'
import { createRoot } from 'react-dom/client'
import type { Root } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it } from 'vitest'

import { RecommendationResultView } from '@/components/recommend/result/RecommendationResultView'
import type { RecommendationResult } from '@/types/recommendation'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root | undefined
let container: HTMLElement | undefined
afterEach(() => {
  if (root) act(() => root?.unmount())
  container?.remove()
  root = undefined
  container = undefined
})

const noCookable = (over: Partial<RecommendationResult> = {}): RecommendationResult =>
  ({
    top_recommendation: { available: false, explanation: 'The closest is Chickpea Fajitas.' },
    closest_recipe: { recipe_id: 'f1', name: 'Chickpea Fajitas' },
    ...over,
  }) as unknown as RecommendationResult

function mount(result: RecommendationResult): HTMLElement {
  container = document.createElement('div')
  document.body.appendChild(container)
  root = createRoot(container)
  act(() =>
    root?.render(
      <MemoryRouter>
        <RecommendationResultView result={result} />
      </MemoryRouter>,
    ),
  )
  return container
}

describe('the escape-hatch line under a closest-match result', () => {
  const alt = { recipe_id: 'p1', name: 'Polskie Nalesniki', cuisine: 'Polish' }

  it('names the dish that can be cooked now, as one line after the result', () => {
    const el = mount(noCookable({ escape_alternative: alt }))
    const line = el.querySelector('[data-testid="escape-hatch"]')
    expect(line?.textContent).toContain(
      'Polskie Nalesniki is ready to cook now, if you’d rather eat than shop.',
    )
    expect(el.querySelector('[data-testid="escape-hatch-link"]')?.getAttribute('href')).toBe(
      '/recipe/p1',
    )
    // After the result, not before it, and the headline is still the closest match.
    expect(el.textContent?.indexOf('The closest is Chickpea Fajitas')).toBeLessThan(
      el.textContent?.indexOf('Polskie Nalesniki is ready') ?? 0,
    )
  })

  it('is dismissible', () => {
    const el = mount(noCookable({ escape_alternative: alt }))
    const dismiss = [...el.querySelectorAll('button')].find((b) => b.textContent === 'Dismiss')
    act(() => dismiss?.click())
    expect(el.querySelector('[data-testid="escape-hatch"]')).toBeNull()
  })

  it('is absent when there is no alternative', () => {
    expect(mount(noCookable()).querySelector('[data-testid="escape-hatch"]')).toBeNull()
  })
})
