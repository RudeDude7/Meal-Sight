import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { WhatCanIMake } from '@/components/pantry/WhatCanIMake'

const getCookableRecipes = vi.fn()
vi.mock('@/api/recipes', () => ({
  getCookableRecipes: (...a: unknown[]) => getCookableRecipes(...a),
}))
// The bug this file guards (2027-01-02): the pantry button scored recipes against the SIZE of the pantry, so a
// realistic pantry (103 items) found nothing. The button must hand the server the WHOLE pantry and show
// whatever cookable recipes come back, however many items there are.

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let host: HTMLDivElement
beforeEach(() => {
  getCookableRecipes.mockReset()
  host = document.createElement('div')
  document.body.appendChild(host)
})
afterEach(() => host.remove())

async function mount(names: string[]): Promise<void> {
  await act(async () => createRoot(host).render(<WhatCanIMake pantryItemNames={names} />))
}
async function press(): Promise<void> {
  const button = [...host.querySelectorAll('button')].find((b) =>
    b.textContent?.includes('Find recipes'),
  )
  await act(async () => button?.click())
}

describe('What can I make?', () => {
  it('sends the whole pantry, however big, and lists what can be cooked with its coverage and gaps', async () => {
    const names = Array.from({ length: 103 }, (_, i) => `item ${i}`)
    getCookableRecipes.mockResolvedValue({
      results: [
        {
          id: '1',
          name: 'Creamy Tomato Soup',
          cuisine: 'British',
          meal_type: 'main',
          cook_time_minutes: 28,
          match_percentage: 0.85,
          matched_ingredient_names: ['Tomato', 'Onion'],
          recipe_ingredient_count: 13,
          missing_ingredient_names: ['passata'],
        },
      ],
      total_matched: 60,
    })
    await mount(names)
    await press()

    expect(getCookableRecipes).toHaveBeenCalledTimes(1)
    expect(getCookableRecipes.mock.calls[0]?.[0]).toHaveLength(103)
    expect(host.textContent).toContain('Creamy Tomato Soup')
    expect(host.textContent).toContain('85%')
    expect(host.textContent).toContain('you have Tomato, Onion')
    expect(host.textContent).toContain('missing passata')
    expect(host.textContent).toContain('Showing the best 1 of the 60 recipes your pantry can cook.')
  })

  it('says plainly when nothing is cookable, without blaming the size of the pantry', async () => {
    getCookableRecipes.mockResolvedValue({ results: [], total_matched: 0 })
    await mount(['salt'])
    await press()
    expect(host.textContent).toContain('Nothing in your pantry covers enough of any recipe')
    expect(host.textContent).not.toContain('proportion')
  })

  it('reports a failed search', async () => {
    getCookableRecipes.mockRejectedValue(new Error('down'))
    await mount(['salt'])
    await press()
    expect(host.textContent).toContain('Could not search recipes.')
  })

  it('does not search an empty pantry', async () => {
    await mount([])
    const button = [...host.querySelectorAll('button')].find((b) =>
      b.textContent?.includes('Find recipes'),
    )
    expect(button?.disabled).toBe(true)
  })
})
