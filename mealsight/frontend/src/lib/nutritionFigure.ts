/** A nutrition figure at a precision that is not false: calories and sodium in whole numbers, grams to a tenth. */
export function figure(value: number | null | undefined, decimals: number, unit = ''): string {
  if (value === null || value === undefined) return '—'
  return `${Number(value.toFixed(decimals))}${unit}`
}
