import { describe, expect, it } from 'vitest'

import { keepRequestFor } from '@/lib/kept'
import type { RecommendationResult } from '@/types/recommendation'

const sections = [
  {
    section: 'pantry' as const,
    items: [
      {
        name: 'flour',
        quantities: [],
        needed_for: ['Pierogi'],
        importance: 'important' as const,
        section: 'pantry' as const,
        is_staple: false,
        verify_note: null,
        checked: false,
      },
    ],
  },
]
const list = { id: 1, status: 'active', created_at: '', sections }

describe('keepRequestFor', () => {
  it('keeps a cookable recommendation that still has things to buy', () => {
    const result = {
      top_recommendation: { available: true, recipe_id: '53019' },
      scaled_recipe: { name: 'Pierogi', target_servings: 2 },
      grocery_list: list,
    } as unknown as RecommendationResult
    expect(keepRequestFor(result, 's1')).toMatchObject({
      session_id: 's1',
      recipe_id: '53019',
      recipe_name: 'Pierogi',
      servings: 2,
    })
  })

  it('keeps the closest recipe of a run that found nothing cookable', () => {
    const result = {
      top_recommendation: { available: false },
      closest_recipe: { recipe_id: '9', name: 'Squash linguine' },
      grocery_list: list,
    } as unknown as RecommendationResult
    expect(keepRequestFor(result, 's1')).toMatchObject({
      recipe_id: '9',
      recipe_name: 'Squash linguine',
      servings: null,
    })
  })

  it('offers nothing when there is nothing to buy or no recipe to name', () => {
    const none = {
      top_recommendation: { available: true, recipe_id: '1' },
      scaled_recipe: { name: 'X', target_servings: 2 },
    } as unknown as RecommendationResult
    expect(keepRequestFor(none, 's1')).toBeNull()
    const nameless = {
      top_recommendation: { available: false },
      grocery_list: list,
    } as unknown as RecommendationResult
    expect(keepRequestFor(nameless, 's1')).toBeNull()
  })
})
