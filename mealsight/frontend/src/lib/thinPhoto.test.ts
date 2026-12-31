import { describe, expect, it } from 'vitest'

import { THIN_COOKABLE_MAX, THIN_PANTRY_MAX, showCupboardPrompt } from '@/lib/thinPhoto'
import type { RecommendationResult } from '@/types/recommendation'

const photo = {
  identified_count: 12,
  added_count: 12,
  updated_count: 0,
  added_names: [],
  updated_names: [],
}
const run = (over: Partial<RecommendationResult>): RecommendationResult => ({
  pantry_update: photo,
  cookable_count: 0,
  pantry_count: 12,
  ...over,
})

describe('the cupboard prompt', () => {
  it('shows after a photo that left nothing cookable in a small pantry', () => {
    expect(showCupboardPrompt(run({}))).toBe(true)
  })
  it('shows when only a couple of recipes are cookable', () => {
    expect(showCupboardPrompt(run({ cookable_count: THIN_COOKABLE_MAX }))).toBe(true)
  })
  it('does not show on a text request, which was never a shelf', () => {
    expect(showCupboardPrompt(run({ pantry_update: null }))).toBe(false)
  })
  it('does not show when plenty is cookable', () => {
    expect(showCupboardPrompt(run({ cookable_count: THIN_COOKABLE_MAX + 1 }))).toBe(false)
  })
  it('does not show on a stocked pantry, where it would be the wrong advice', () => {
    expect(showCupboardPrompt(run({ pantry_count: THIN_PANTRY_MAX + 1 }))).toBe(false)
  })
})
