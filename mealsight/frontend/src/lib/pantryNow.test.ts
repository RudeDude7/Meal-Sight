import { describe, expect, it } from 'vitest'

import { pantryNowLines } from '@/lib/pantryNow'
import type { DeductedIngredient } from '@/types/cook'
import type { PantryItem } from '@/types/pantry'

const took = (name: string, extra: Partial<DeductedIngredient> = {}): DeductedIngredient => ({
  name,
  before: 500,
  after: 475,
  quantity_removed: 25,
  quantity_requested: 25,
  short_by: 0,
  unit: 'g',
  ...extra,
})
const row = (extra: Partial<PantryItem>): PantryItem =>
  ({
    id: 1,
    name: 'butter',
    quantity: 1,
    unit: 'container',
    category: 'dairy',
    freshness_status: 'fresh',
    estimated_shelf_days: null,
    days_remaining: null,
    ...extra,
  }) as PantryItem

describe('what the pantry holds now for the lines a cook took from', () => {
  it('reads a container by what is left of it now, not by what the cook once changed', () => {
    const lines = pantryNowLines(
      [took('Butter')],
      [
        row({
          display_name: 'Butter',
          package_amount: 500,
          package_unit: 'g',
          remaining_amount: 450,
          fullness: 0.9,
        }),
      ],
    )

    expect(lines).toEqual(['Butter: 450 g left of 500 g'])
  })

  it('finds a row by the name it is shown under, or by its own name, in any case', () => {
    expect(
      pantryNowLines(
        [took('PLAIN FLOUR')],
        [row({ name: 'x', display_name: 'plain flour', quantity_text: '3 bags' })],
      ),
    ).toEqual(['PLAIN FLOUR: 3 bags'])
    expect(pantryNowLines([took('Butter')], [row({ quantity_text: '2 packs' })])).toEqual([
      'Butter: 2 packs',
    ])
  })

  it('says a plain count with its unit, and an unknown quantity as unknown', () => {
    expect(
      pantryNowLines([took('Egg')], [row({ name: 'egg', quantity: 6, unit: 'count' })]),
    ).toEqual(['Egg: 6 count'])
    expect(pantryNowLines([took('Egg')], [row({ name: 'egg', quantity: null })])).toEqual([
      'Egg: quantity unknown',
    ])
  })

  it('a row that is gone says so: none left when it was used up, otherwise no longer in the pantry', () => {
    expect(pantryNowLines([took('Egg', { used_up: true })], [])).toEqual(['Egg: none left'])
    expect(pantryNowLines([took('Egg')], [])).toEqual(['Egg: no longer in your pantry'])
  })
})
