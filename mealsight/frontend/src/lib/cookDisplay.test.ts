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

describe('deductedLine for a packaged amount', () => {
  it('shows grams before and after and how many containers are left', () => {
    expect(
      deductedLine({
        name: 'Peanut Butter',
        before: 450,
        after: 321,
        quantity_removed: 129,
        quantity_requested: 129,
        short_by: 0,
        unit: 'g',
        containers_left: 1,
        container_unit: 'jar',
      }),
    ).toBe('Peanut Butter: 450 g → 321 g (1 jar left)')
  })

  it('says all used up when the last of it went', () => {
    const line = deductedLine({
      name: 'Peanut Butter',
      before: 100,
      after: 0,
      quantity_removed: 100,
      quantity_requested: 258,
      short_by: 158,
      unit: 'g',
      containers_left: 0,
      container_unit: 'jar',
    })
    expect(line).toContain('(all used up)')
    expect(line).toContain('the recipe wanted 258 g, only 100 g was on hand')
  })
})

describe('notDeductedLine', () => {
  it('explains an amount that could not be converted', () => {
    const line = notDeductedLine({
      name: 'Mystery Syrup',
      reason: 'cannot_convert',
      recipe_quantity: 1,
      recipe_unit: 'cup',
      pantry_quantity: 500,
      pantry_unit: 'g',
    })
    expect(line).toContain('1 cup')
    expect(line).toContain('turned into g')
    expect(line).toContain('left as it was')
    expect(line).not.toContain('It could be turned into')
  })

  it('says which unit WOULD convert, and that the amount left must be given in it', () => {
    const line = notDeductedLine({
      name: 'Harissa',
      reason: 'cannot_convert',
      recipe_quantity: 2,
      recipe_unit: 'tsp',
      pantry_quantity: 200,
      pantry_unit: 'g',
      would_work_unit: 'ml',
    })
    expect(line).toContain('can’t be turned into g')
    expect(line).toContain('It could be turned into ml')
    expect(line).toContain('how much is left in ml')
  })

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
