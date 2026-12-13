import { describe, expect, it } from 'vitest'

import { deductedLine, notDeductedLine } from '@/lib/cookDisplay'

describe('deductedLine', () => {
  it('shows a plain countable deduction', () => {
    expect(
      deductedLine({
        name: 'Egg',
        before: 10,
        after: 8,
        quantity_removed: 2,
        quantity_requested: 2,
        short_by: 0,
        unit: null,
      }),
    ).toBe('Egg: 10 → 8')
  })

  it('says so when the pantry held less than the recipe wanted', () => {
    const line = deductedLine({
      name: 'Egg',
      before: 1,
      after: 0,
      quantity_removed: 1,
      quantity_requested: 3,
      short_by: 2,
      unit: null,
    })
    expect(line).toContain('the recipe wanted 3, only 1 was on hand')
  })
})

describe('notDeductedLine', () => {
  it('explains a unit mismatch in both units', () => {
    const line = notDeductedLine({
      name: 'Peanut Butter',
      reason: 'unit_mismatch',
      recipe_quantity: 1,
      recipe_unit: 'cup',
      pantry_quantity: 2,
      pantry_unit: 'jar',
    })
    expect(line).toContain('1 cup')
    expect(line).toContain('jar')
    expect(line).toContain('left as it was')
  })

  it('stays quiet about items that were simply not part of the cook', () => {
    expect(notDeductedLine({ name: 'Salt', reason: 'not_in_pantry' })).toBeNull()
  })
})
