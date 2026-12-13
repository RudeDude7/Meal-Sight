import { describe, expect, it } from 'vitest'

import { headline, listNames, transitionBetween, unlockCaption } from '@/lib/explore'
import type { ExploreRecipe, ExploreResult } from '@/types/recommendation'

const recipe = (id: string, name: string): ExploreRecipe => ({
  recipe_id: id,
  name,
  cuisine: null,
  cook_time_minutes: null,
  match_score: 1,
  can_cook: true,
  still_missing: [],
  newly_cookable: true,
})

const answer = (over: Partial<ExploreResult> = {}): ExploreResult => ({
  pool_size: 20,
  considered: 18,
  excluded: [],
  ticked: [],
  dropped_ticks: [],
  unenforced_restrictions: [],
  ingredients: [],
  cookable: [],
  cookable_before: 0,
  closest: [],
  elapsed_ms: 3,
  ...over,
})

describe('explorer wording', () => {
  it('lists names in plain English', () => {
    expect(listNames(['eggs'])).toBe('eggs')
    expect(listNames(['eggs', 'sugar'])).toBe('eggs and sugar')
    expect(listNames(['eggs', 'sugar', 'flour'])).toBe('eggs, sugar and flour')
  })

  it('counts a long selection instead of listing every name', () => {
    const many = Array.from({ length: 12 }, (_, i) => `item ${i}`)
    expect(headline(answer({ ticked: many, cookable: [recipe('c', 'Cookies')] }))).toBe(
      'With these 12 ingredients, 1 recipe becomes cookable.',
    )
  })

  it('says what an ingredient would do, including when it unlocks nothing on its own', () => {
    expect(unlockCaption(2, 5)).toBe('unlocks 2 on its own')
    expect(unlockCaption(0, 4)).toBe('unlocks none on its own · needed by 4 recipes')
    expect(unlockCaption(0, 1)).toBe('unlocks none on its own · needed by 1 recipe')
  })

  it('headlines the answer for no ticks, ticks that open nothing, and ticks that open something', () => {
    expect(headline(answer())).toMatch(/Tick ingredients/)
    expect(headline(answer({ ticked: ['egg'] }))).toBe('With egg, still nothing is cookable.')
    expect(
      headline(
        answer({ ticked: ['egg', 'sugar'], cookable: [recipe('c', 'Peanut Butter Cookies')] }),
      ),
    ).toBe('With egg and sugar, 1 recipe becomes cookable.')
  })
})

describe('transitionBetween', () => {
  it('names what opened and what closed since the last answer', () => {
    const before = answer({ cookable: [recipe('a', 'Soup')] })
    const after = answer({ cookable: [recipe('c', 'Cookies')] })
    expect(transitionBetween(before, after)).toEqual({ opened: ['Cookies'], closed: ['Soup'] })
    expect(transitionBetween(null, after)).toEqual({ opened: ['Cookies'], closed: [] })
    expect(transitionBetween(after, after)).toEqual({ opened: [], closed: [] })
  })
})
