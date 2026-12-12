import { describe, expect, it } from 'vitest'

import { describeDaysLeft, describeDuration, formatExpiryDate } from '@/lib/expiry'

describe('expiry wording', () => {
  it('formats a calendar date without shifting it by the viewer’s timezone', () => {
    expect(formatExpiryDate('2026-12-14')).toBe('Dec 14, 2026')
    expect(formatExpiryDate('2027-01-01')).toBe('Jan 1, 2027')
  })

  it('counts days in words', () => {
    expect(describeDaysLeft(5)).toBe('5d left')
    expect(describeDaysLeft(0)).toBe('expires today')
    expect(describeDaysLeft(-2)).toBe('2d overdue')
  })

  it('writes a duration the way a pack would', () => {
    expect(describeDuration(6, 'months')).toBe('6 months')
    expect(describeDuration(1, 'weeks')).toBe('1 week')
  })
})
