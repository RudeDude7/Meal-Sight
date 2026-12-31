import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { CookableResult } from '@/components/recommend/result/CookableResult'
import type { RecommendationResult } from '@/types/recommendation'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

vi.mock('@/api/recipes', () => ({
  getRecipe: vi.fn().mockResolvedValue({
    id: 'r1',
    name: 'Frittata',
    cuisine: null,
    meal_type: null,
    cook_time_minutes: 20,
    difficulty: null,
    servings_base: 4,
    dietary_tags: [],
    ingredients: [],
    steps: ['Cook it.'],
    image_url: null,
  }),
}))
vi.mock('@/api/cook', () => ({ postCook: vi.fn() }))

const hosts: HTMLElement[] = []
afterEach(() => hosts.splice(0).forEach((h) => h.remove()))

const RESULT: RecommendationResult = {
  recipe_id: 'r1',
  scaled_recipe: {
    id: 'r1',
    name: 'Frittata',
    original_servings: 4,
    target_servings: 4,
    scale_factor: 1,
    ingredients: [
      { name: 'Eggs', quantity_display: '3', unit: null, importance: 'critical' },
      { name: 'Flour', quantity_display: '1', unit: 'cup', importance: 'important' },
    ],
    cook_time_minutes: 20,
    cook_time_adjusted: false,
    cook_time_note: null,
  },
  matched_ingredients: [
    { name: 'Eggs', quantity_display: '3', unit: null },
    { name: 'Flour', quantity_display: '1', unit: 'cup' },
  ],
  sufficiency: {
    servings: 4,
    checked_count: 1,
    not_checked_count: 1,
    short: [
      {
        name: 'Eggs',
        importance: 'critical',
        status: 'short',
        need: 3,
        have: 1,
        unit: null,
        note: 'Eggs: have 1 of 3',
      },
    ],
    not_checked: [
      {
        name: 'Flour',
        importance: 'important',
        status: 'not_checked',
        need: null,
        have: null,
        unit: null,
        note: 'the pantry holds it as 1 bag with no amount entered',
      },
    ],
  },
}

describe('the recommendation’s ingredient list', () => {
  it('shows a short line and the not-checked count under the ingredients, and the recipe is still cookable', async () => {
    const host = document.createElement('div')
    document.body.append(host)
    hosts.push(host)
    await act(async () => {
      createRoot(host).render(<CookableResult result={RESULT} />)
    })

    expect(host.querySelector('[data-testid="sufficiency-short"]')?.textContent).toContain(
      'Eggs: have 1 of 3',
    )
    expect(host.querySelector('[data-testid="sufficiency-not-checked"]')?.textContent).toContain(
      'Quantities not checked for 1 of 2 lines you have.',
    )
    expect(host.textContent).toContain('Frittata') // still the recommendation
  })

  it('writes a counted name and a unit in agreement with their quantity, as the server worded them', async () => {
    const result: RecommendationResult = {
      ...RESULT,
      scaled_recipe: {
        ...RESULT.scaled_recipe!,
        ingredients: [
          {
            name: 'Tomatoes',
            quantity_display: '1',
            unit: null,
            importance: 'critical',
            name_text: 'Tomato',
          },
          {
            name: 'Parsley',
            quantity_display: '2',
            unit: 'bunch',
            importance: 'important',
            unit_text: 'bunches',
            name_text: 'Parsley',
          },
        ],
      },
      matched_ingredients: [
        { name: 'Tomatoes', quantity_display: '1', unit: null },
        { name: 'Parsley', quantity_display: '2', unit: 'bunch' },
      ],
    }
    const host = document.createElement('div')
    document.body.append(host)
    hosts.push(host)
    await act(async () => {
      createRoot(host).render(<CookableResult result={result} />)
    })
    expect(host.textContent).toContain('1 Tomato')
    expect(host.textContent).not.toContain('1 Tomatoes')
    expect(host.textContent).toContain('2 bunches Parsley')
  })
})
