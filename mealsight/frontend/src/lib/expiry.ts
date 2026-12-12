import type { PantryItem } from '@/types/pantry'

/** "2026-12-14" as a calendar date in the viewer's zone, not as UTC midnight (which can read as the day before). */
function calendarDate(iso: string): Date {
  const [year, month, day] = iso.split('-').map(Number)
  return new Date(year ?? 1970, (month ?? 1) - 1, day ?? 1)
}

/** "Dec 14, 2026". */
export function formatExpiryDate(iso: string): string {
  return calendarDate(iso).toLocaleDateString('en-US', {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
  })
}

export function isExpired(item: PantryItem): boolean {
  return item.days_remaining !== null && item.days_remaining < 0
}

function plural(count: number, unit: string): string {
  return `${count} ${unit}${count === 1 ? '' : 's'}`
}

/** "6 months", "1 week": a duration as the pack would print it. */
export function describeDuration(value: number, unit: string): string {
  return plural(value, unit.replace(/s$/, ''))
}

/** "3d left", "today", "2d overdue": the countdown alone, with no claim about where the date came from. */
export function describeDaysLeft(days: number): string {
  if (days < 0) return `${Math.abs(days)}d overdue`
  if (days === 0) return 'expires today'
  return `${days}d left`
}

/**
 * What the row says about an item's expiry, and where the date came from. The difference matters: "what the
 * carton says" and "we guessed from a table" must never look the same.
 *
 * - estimated: a tilde and the word "estimated" (a guess about a typical item, not this one).
 * - printed:   the date itself, written as the pack's date.
 * - derived:   the date, and the two facts it was worked out from.
 */
export function describeExpiry(item: PantryItem): {
  headline: string
  detail: string | null
  hint: string | null
} {
  if (item.days_remaining === null || item.expiry_date === null) {
    return { headline: 'no expiry estimate', detail: null, hint: null }
  }
  const left = describeDaysLeft(item.days_remaining)
  const when = formatExpiryDate(item.expiry_date)
  const verb = item.days_remaining < 0 ? 'Expired' : 'Expires'
  if (item.expiry_source === 'printed') {
    return {
      headline: `${verb} ${when} · ${left}`,
      detail: null,
      hint: 'The expiry date you entered from the pack.',
    }
  }
  if (
    item.expiry_source === 'derived' &&
    item.manufactured_date &&
    item.duration_value &&
    item.duration_unit
  ) {
    return {
      headline: `${verb} ${when} · ${left}`,
      detail: `Made ${formatExpiryDate(item.manufactured_date)}, lasts ${describeDuration(item.duration_value, item.duration_unit)}`,
      hint: 'Worked out from the manufacture date and duration you entered.',
    }
  }
  const explanation = `Estimated ${when}, from a typical shelf life for ${item.category}. Set the date from the pack to replace it.`
  return {
    headline: `~${left} (estimated)`,
    // Spelled out only once it matters: an expired estimate is a guess the user may want to overrule. Otherwise
    // it is the hover text, so a list of estimates stays quiet.
    detail: item.days_remaining < 0 ? explanation : null,
    hint: explanation,
  }
}
