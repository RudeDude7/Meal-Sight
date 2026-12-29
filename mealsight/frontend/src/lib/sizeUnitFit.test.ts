import { describe, expect, it } from 'vitest'

import { sizeUnitWarning } from '@/lib/sizeUnitFit'
import type { SizeUnitFit } from '@/types/pantry'

const HARISSA: SizeUnitFit = {
  lines: 2,
  works: { g: 0, ml: 2 },
  cannot: { g: ['tbsp', 'tsp'], ml: [] },
}
const tracked = { name: 'Harissa', tracked: true, currentUnit: 'g' }

describe('sizeUnitWarning', () => {
  it('names the unit that would work when the chosen one cannot convert the recipes’ lines', () => {
    const text = sizeUnitWarning(HARISSA, 'g', tracked)
    expect(text).toContain('tbsp, tsp')
    expect(text).toContain('can’t be turned into g')
    expect(text).toContain('2 of 2 recipe lines')
    expect(text).toContain('A size in ml turns all of them')
  })

  it('on a row already sized in another unit, says to give how much is left in the new one', () => {
    expect(sizeUnitWarning(HARISSA, 'g', tracked)).toContain('also enter how much is left in ml')
    const fresh = sizeUnitWarning(HARISSA, 'g', { ...tracked, tracked: false, currentUnit: null })
    expect(fresh).not.toContain('how much is left')
  })

  it('says nothing when the chosen unit converts every line, or nothing is known', () => {
    expect(sizeUnitWarning(HARISSA, 'ml', tracked)).toBeNull()
    expect(sizeUnitWarning(null, 'g', tracked)).toBeNull()
    expect(
      sizeUnitWarning(
        { lines: 0, works: { g: 0, ml: 0 }, cannot: { g: [], ml: [] } },
        'g',
        tracked,
      ),
    ).toBeNull()
  })

  it('does not point at a unit that does no better', () => {
    const fit: SizeUnitFit = {
      lines: 1,
      works: { g: 0, ml: 0 },
      cannot: { g: ['count'], ml: ['count'] },
    }
    const text = sizeUnitWarning(fit, 'g', tracked)
    expect(text).toContain('No size unit does better')
    expect(text).not.toContain('A size in')
  })
})
