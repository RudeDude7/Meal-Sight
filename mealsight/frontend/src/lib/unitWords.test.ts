import { describe, expect, it } from 'vitest'

import words from '../../../test_data/unit_words.json'
import { canonicalUnit, comparisonUnit } from '@/lib/unitWords'
import { isCountUnit } from '@/lib/countText'

// The same list tests/test_units.py runs on the backend: both sides must agree on every word.
describe('unit words (parity with the backend list)', () => {
  it.each(words.pairs)('%s and %s are the same unit', (a, b) => {
    expect(comparisonUnit(a)).toBe(comparisonUnit(b))
  })
  it.each(words.intact)('%s survives intact', (w) => {
    expect(canonicalUnit(w)).toBe(w)
  })
  it.each(words.different)('%s and %s differ', (a, b) => {
    expect(comparisonUnit(a)).not.toBe(comparisonUnit(b))
  })
  it('counts the pieces the backend counts, plural spelled out too', () => {
    expect(isCountUnit('Cloves')).toBe(true)
    expect(isCountUnit('tins')).toBe(true)
    expect(isCountUnit('loaves')).toBe(false)
    expect(isCountUnit('glasses')).toBe(false)
    expect(isCountUnit('g')).toBe(false)
  })
})
