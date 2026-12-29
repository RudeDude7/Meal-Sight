import { describe, expect, it } from 'vitest'

import {
  amountError,
  amountFields,
  blankAmount,
  formatAmount,
  containerSizeUnit,
  fullnessColor,
  isContainerUnit,
  LOW_FULLNESS,
  fullnessView,
  unitsOfKind,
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
    expect(view?.color).toBe(fullnessColor(322 / 450))
  })

  it('claims no size and no count for containers of different sizes: only what is left', () => {
    const view = fullnessView({
      ...base,
      quantity: 3,
      package_amount: 833.33,
      package_unit: 'g',
      remaining_amount: 2468.76,
      fullness: 0.99,
      sizes_differ: true,
    })
    expect(view?.text).toBe('2.5 kg left')
    expect(view?.text).not.toContain('×')
    expect(view?.text).not.toContain('833')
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

describe('LOW_FULLNESS', () => {
  it('is the red end of the bar, the same level the server offers a re-buy at', () => {
    expect(LOW_FULLNESS).toBe(0.15)
    expect(fullnessColor(0)).toBe('rgb(178, 58, 46)')
  })
})

describe('fullnessColor', () => {
  it('is red when empty, amber near 40% and green when full', () => {
    expect(fullnessColor(0)).toBe('rgb(178, 58, 46)')
    expect(fullnessColor(0.4)).toBe('rgb(199, 134, 43)')
    expect(fullnessColor(1)).toBe('rgb(63, 91, 62)')
  })

  it('changes steadily rather than in steps: every sampled fraction has its own colour', () => {
    const colors = [0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.85].map(fullnessColor)
    expect(new Set(colors).size).toBe(colors.length)
  })

  it('never goes outside the range', () => {
    expect(fullnessColor(-1)).toBe(fullnessColor(0))
    expect(fullnessColor(3)).toBe(fullnessColor(1))
  })
})

describe('the container a size is for', () => {
  it('reads a bottle or carton in ml and a bag or jar in g', () => {
    expect(containerSizeUnit('bottle')).toBe('ml')
    expect(containerSizeUnit('cartons')).toBe('ml')
    expect(containerSizeUnit('bag')).toBe('g')
    expect(containerSizeUnit('jars')).toBe('g')
    expect(containerSizeUnit(null)).toBe('g')
  })
  it('knows which units name a container', () => {
    expect(isContainerUnit('bags')).toBe(true)
    expect(isContainerUnit('count')).toBe(false)
    expect(isContainerUnit('cup')).toBe(false)
  })
  it('offers mass units, volume units or both', () => {
    expect(unitsOfKind(['g'])).toEqual(['g', 'kg', 'oz', 'lb'])
    expect(unitsOfKind(['ml'])).toEqual(['ml', 'l'])
    expect(unitsOfKind(['g', 'ml'])).toHaveLength(6)
  })
})
