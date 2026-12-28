import { describe, expect, it } from 'vitest'

import { deductedLine } from '@/lib/cookDisplay'
import { formatCount, isCountUnit } from '@/lib/countText'

describe('a count in eighths, like a recipe', () => {
  it.each([
    [4.75, '4 3/4'],
    [0.25, '1/4'],
    [5, '5'],
    [1.5, '1 1/2'],
    [0.125, '1/8'],
    [4.7501, '4 3/4'],
    [4.83, '4.83'], // not an eighth: it stays the decimal it is
  ])('%s reads %s', (value, text) => {
    expect(formatCount(value)).toBe(text)
  })

  it('knows what is counted one by one', () => {
    for (const unit of [null, '', 'count', 'each', 'clove', 'cans'])
      expect(isCountUnit(unit)).toBe(true)
    for (const unit of ['g', 'ml', 'cup', 'jar', 'tbsp']) expect(isCountUnit(unit)).toBe(false)
  })
})

describe('the cook receipt', () => {
  const base = {
    quantity_removed: 0.25,
    quantity_requested: 0.25,
    short_by: 0,
    unit: null,
  }
  it('shows a quarter of a tomato as a quarter', () => {
    expect(deductedLine({ ...base, name: 'tomato', before: 5, after: 4.75 })).toBe(
      'tomato: 5 → 4 3/4',
    )
  })
  it('says when a row was used up', () => {
    expect(deductedLine({ ...base, name: 'tomato', before: 0.3, after: 0, used_up: true })).toBe(
      'tomato: 1/4 → none left'.replace('1/4', '0.3'),
    )
  })
  it('says why a whole egg came off when the recipe needed half', () => {
    expect(
      deductedLine({
        ...base,
        name: 'Eggs',
        before: 12,
        after: 11,
        quantity_removed: 1,
        needed_exactly: 0.5,
      }),
    ).toBe('Eggs: 12 → 11 (the recipe needed 1/2; eggs are not split)')
  })
  it('says a tin is used whole, and a single egg is not split', () => {
    expect(
      deductedLine({
        ...base,
        name: 'Chopped Tomatoes',
        unit: 'can',
        before: 3,
        after: 2,
        needed_exactly: 0.5,
      }),
    ).toContain('(the recipe needed 1/2; a can is used whole)')
    expect(
      deductedLine({ ...base, name: 'Egg', before: 3, after: 2, needed_exactly: 0.25 }),
    ).toContain('an egg is not split')
  })
  it('says "about" when a typical size was used for a draw from a tracked container', () => {
    expect(
      deductedLine({
        ...base,
        name: 'Onion',
        unit: 'g',
        before: 450,
        after: 340,
        quantity_removed: 110,
        quantity_requested: 110,
        approximate: true,
      }),
    ).toBe(
      'Onion: 450 g → about 340 g (about: a typical size was used. Edit the amount in the Pantry if yours differs)',
    )
  })
  it('leaves a measure as the number it is', () => {
    expect(
      deductedLine({ ...base, name: 'olive oil', before: 750, after: 742.61, unit: 'ml' }),
    ).toBe('olive oil: 750 ml → 742.61 ml')
  })
})
