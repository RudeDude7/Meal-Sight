/** Units a pantry row or recipe line counts one by one (the backend's is_discrete): a count, or a whole piece. */
const COUNT_UNITS = new Set([
  '',
  'count',
  'each',
  'piece',
  'pc',
  'whole',
  'unit',
  'item',
  'ea',
  'clove',
  'slice',
  'can',
  'tin',
  'stick',
  'fillet',
])

export function isCountUnit(unit: string | null | undefined): boolean {
  const text = (unit ?? '').trim().toLowerCase().replace(/\.$/, '')
  const singular = text.endsWith('s') && text.length > 3 ? text.slice(0, -1) : text
  return COUNT_UNITS.has(singular)
}

/**
 * A count as a person says it, in eighths like a recipe: 4.75 is "4 3/4", 0.25 is "1/4". Within 1/64 of an eighth it
 * IS that eighth; further off it stays the decimal it is, never rounded into a fraction it is not. The same rule as
 * the backend's count_text, so the page and the receipt agree.
 */
export function formatCount(value: number): string {
  const eighths = Math.round(value * 8)
  if (Math.abs(value - eighths / 8) > 1 / 64) return String(Number(value.toFixed(2)))
  const whole = Math.floor(eighths / 8)
  const remainder = eighths % 8
  if (remainder === 0) return String(whole)
  let numerator = remainder
  let denominator = 8
  while (numerator % 2 === 0) {
    numerator /= 2
    denominator /= 2
  }
  return whole === 0 ? `${numerator}/${denominator}` : `${whole} ${numerator}/${denominator}`
}
