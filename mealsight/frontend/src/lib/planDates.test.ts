import { describe, expect, it } from 'vitest'

import { addDays, daysBetween, formatDay, isIsoDate, todayIn } from '@/lib/planDates'

describe('formatDay', () => {
  it('reads as a real date, not a day number', () => {
    expect(formatDay('2026-12-15')).toBe('Tue Dec 15')
    expect(formatDay('2026-12-14')).toBe('Mon Dec 14')
  })

  it('does not shift a day when the viewer is west of UTC', () => {
    // A date-only string parsed as local time would show the previous day in the Americas.
    expect(formatDay('2026-01-01')).toBe('Thu Jan 1')
  })

  it('leaves something that is not a date alone', () => {
    expect(formatDay('soon')).toBe('soon')
  })
})

describe('addDays and daysBetween', () => {
  it('crosses month and year ends', () => {
    expect(addDays('2026-12-30', 3)).toBe('2027-01-02')
    expect(addDays('2026-02-27', 2)).toBe('2026-03-01')
  })

  it('agree with each other', () => {
    expect(daysBetween('2026-12-13', addDays('2026-12-13', 9))).toBe(9)
    expect(daysBetween('2026-12-15', '2026-12-13')).toBe(-2)
  })
})

describe('isIsoDate', () => {
  it('rejects impossible dates', () => {
    expect(isIsoDate('2026-12-15')).toBe(true)
    expect(isIsoDate('2026-02-30')).toBe(false)
    expect(isIsoDate('12/15/2026')).toBe(false)
  })
})

describe('todayIn', () => {
  it('is the date in the viewer’s zone, which can differ from UTC', () => {
    const instant = new Date('2026-12-14T03:30:00Z') // still Dec 13 in Toronto, already Dec 14 in UTC
    expect(todayIn('America/Toronto', instant)).toBe('2026-12-13')
    expect(todayIn('UTC', instant)).toBe('2026-12-14')
    expect(todayIn('Asia/Tokyo', instant)).toBe('2026-12-14')
  })

  it('falls back to UTC for a zone it does not know', () => {
    expect(todayIn('Not/AZone', new Date('2026-12-14T03:30:00Z'))).toBe('2026-12-14')
  })
})
