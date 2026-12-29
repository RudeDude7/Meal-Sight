import type { SizeUnitFit } from '@/types/pantry'

/**
 * What to say before a container size is saved in a unit the recipes cannot be drawn in. `fit` is the server's
 * answer (GET /api/pantry/{id}/size-units: for g and for ml, how many of the recipe lines that use this item
 * convert), so the rule is the cook's own and nothing is decided here. Null when the unit is fine, or when
 * nothing is known (no recipe uses the item). It only warns: saving is never blocked.
 */
export function sizeUnitWarning(
  fit: SizeUnitFit | null,
  unit: string,
  options: { name: string; tracked: boolean; currentUnit: string | null },
): string | null {
  if (!fit || fit.lines === 0 || (unit !== 'g' && unit !== 'ml')) return null
  const works = fit.works[unit] ?? 0
  if (works === fit.lines) return null
  const other = unit === 'g' ? 'ml' : 'g'
  const otherWorks = fit.works[other] ?? 0
  const failing = (fit.cannot[unit] ?? []).join(', ')
  const lead =
    `Recipes use ${options.name} in ${failing}, which can’t be turned into ${unit} ` +
    `(${fit.lines - works} of ${fit.lines} recipe lines), so cooking would leave it as it was.`
  if (otherWorks <= works) return `${lead} No size unit does better, so you can still save it.`
  const switching = options.tracked && options.currentUnit !== null && options.currentUnit !== other
  return (
    `${lead} A size in ${other} turns ${otherWorks === fit.lines ? 'all' : `${otherWorks} of ${fit.lines}`} ` +
    `of them.` +
    (switching
      ? ` To change an item already sized in ${options.currentUnit}, also enter how much is left in ${other}.`
      : '')
  )
}
