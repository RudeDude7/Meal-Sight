import { describe, expect, it } from 'vitest'

import { constraintSummary, recordedServings, splitRecordedResponse } from '@/lib/interactionView'

const RECORDED = `# Pierogi
Cook time: 19 minutes

Ingredients (for 2 servings):
- 1 Butter

Steps:
1. Melt.

Ingredient match: 0.7444
Missing: sour cream, baking powder

Why this recipe:
- Ingredients: You have 6 of 9.`

describe('splitRecordedResponse', () => {
  it('keeps the verdict and drops the recipe text that can be rebuilt', () => {
    const result = splitRecordedResponse(RECORDED)
    expect(result.hadRecipeText).toBe(true)
    expect(result.verdict.startsWith('Ingredient match: 0.7444')).toBe(true)
    expect(result.verdict).toContain('Why this recipe:')
    expect(result.verdict).not.toContain('Steps:')
  })

  it('shows a response with no verdict marker whole', () => {
    const text = 'Nothing cookable this run.'
    expect(splitRecordedResponse(text)).toEqual({ verdict: text, hadRecipeText: false })
  })

  it('does not treat a marker in the middle of a line as the verdict', () => {
    const text = 'We noted the Ingredient match: here is not a line start'
    expect(splitRecordedResponse(text).hadRecipeText).toBe(false)
  })
})

describe('recordedServings', () => {
  it('reads a positive whole serving count', () => {
    expect(recordedServings({ servings: 2 })).toBe(2)
  })

  it.each([null, {}, { servings: 0 }, { servings: 1.5 }, { servings: '2' }])(
    'returns null for %j',
    (constraints) => {
      expect(recordedServings(constraints as Record<string, unknown> | null)).toBeNull()
    },
  )
})

describe('constraintSummary', () => {
  it('names only what was recorded', () => {
    const summary = constraintSummary({
      servings: 2,
      max_cook_time_minutes: 45,
      dietary_restrictions: ['vegetarian'],
      avoid_ingredients: ['mushroom'],
      avoid_dishes: [],
      mood_or_preference: 'wants something quick',
      cuisine_preference: null,
    })
    expect(summary).toEqual([
      '2 servings',
      'up to 45 min',
      'vegetarian',
      'no mushroom',
      'wants something quick',
    ])
  })

  it('is empty when no constraints were recorded', () => {
    expect(constraintSummary(null)).toEqual([])
  })
})
