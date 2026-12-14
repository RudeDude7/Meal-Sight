import { describe, expect, it } from 'vitest'

import {
  amountError,
  amountFields,
  blankAmount,
  formatAmount,
  fullnessTone,
  fullnessView,
} from '@/lib/packageAmount'
import type { PantryItem } from '@/types/pantry'

const base: PantryItem = {
  id: 1,
  name: 'peanut butter',
  quantity: 1,
  unit: 'jar',
  category: 'other',
  freshness_status: 'fresh',
  estimated_shelf_days: 90,
  days_remaining: 80,
  added_date: '2026-12-01T00:00:00',
  last_seen_date: '2026-12-01T00:00:00',
  source: 'manual',
  expiry_date: null,
  expiry_source: 'estimated',
  manufactured_date: null,
  duration_value: null,
  duration_unit: null,
}

describe('amount drafts', () => {
  it('treats a blank amount as no amount at all', () => {
    expect(amountError(blankAmount())).toBeNull()
    expect(amountFields(blankAmount())).toEqual({})
  })

  it('rejects zero and non-numbers in words', () => {
    expect(amountError({ size: '0', unit: 'g' })).toContain('more than 0')
    expect(amountError({ size: 'lots', unit: 'g' })).toContain('more than 0')
  })

  it('sends the typed size with its unit', () => {
    expect(amountFields({ size: '450', unit: 'g' })).toEqual({
      package_amount: 450,
      package_amount_unit: 'g',
    })
  })
})

describe('formatAmount', () => {
  it('switches to kg and l from a thousand', () => {
    expect(formatAmount(322, 'g')).toBe('322 g')
    expect(formatAmount(1200, 'g')).toBe('1.2 kg')
    expect(formatAmount(1500, 'ml')).toBe('1.5 l')
  })
})

describe('fullnessView', () => {
  it('is null for an item with no amount, so it shows what it shows today', () => {
    expect(fullnessView(base)).toBeNull()
  })

  it('says what is left of what size', () => {
    const view = fullnessView({
      ...base,
      package_amount: 450,
      package_unit: 'g',
      remaining_amount: 322,
      fullness: 322 / 450,
    })
    expect(view?.text).toBe('322 g left of 450 g')
    expect(view?.tone).toBe('positive')
  })

  it('names the containers when there is more than one', () => {
    const view = fullnessView({
      ...base,
      quantity: 2,
      package_amount: 450,
      package_unit: 'g',
      remaining_amount: 700,
      fullness: 700 / 900,
    })
    expect(view?.text).toBe('700 g left of 2 × 450 g')
  })
})

describe('fullnessTone', () => {
  it('moves from plenty to low to nearly gone', () => {
    expect([0.9, 0.4, 0.2, 0.15, 0.05].map(fullnessTone)).toEqual([
      'positive',
      'active',
      'active',
      'negative',
      'negative',
    ])
  })
})
