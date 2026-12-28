import { formatCount, isCountUnit } from '@/lib/countText'
import type { DeductedIngredient, SkippedIngredient } from '@/types/cook'

function withUnit(quantity: number, unit: string | null | undefined): string {
  return unit ? `${quantity} ${unit}` : `${quantity}`
}

function containersLeft(item: DeductedIngredient): string {
  if (item.containers_left == null) return ''
  const name = item.container_unit ?? 'container'
  return item.containers_left === 0 ? ' (all used up)' : ` (${item.containers_left} ${name} left)`
}

/** "egg: 10 → 8", plus how short the pantry was when the recipe wanted more than it held. */
export function deductedLine(item: DeductedIngredient): string {
  // A draw from a packaged item's amount reads "450 g → 321 g (1 jar left)"; a plain count reads "10 → 8".
  // A count reads in eighths ("5 → 4 3/4"); a row used up says so.
  const counted = isCountUnit(item.unit)
  const say = (n: number): string => (counted ? formatCount(n) : String(n))
  const base =
    item.unit && !counted
      ? `${item.name}: ${item.before} ${item.unit} → ${item.after} ${item.unit}${containersLeft(item)}`
      : `${item.name}: ${say(item.before)} → ${item.used_up ? 'none left' : say(item.after)}`
  if (item.short_by > 0) {
    return `${base} (the recipe wanted ${withUnit(item.quantity_requested, item.unit)}, only ${withUnit(item.quantity_removed, item.unit)} was on hand)`
  }
  return base
}

/** Lines for what was left alone because the quantity could not be subtracted honestly; none otherwise. */
export function notDeductedLine(item: SkippedIngredient): string | null {
  if (item.reason === 'unit_mismatch') {
    return (
      `${item.name}: the recipe used ${withUnit(item.recipe_quantity ?? 0, item.recipe_unit)} but your pantry ` +
      `counts it in ${item.pantry_unit ?? 'no unit'}, so it was left as it was. Adjust it in the Pantry.`
    )
  }
  if (item.reason === 'cannot_convert') {
    return (
      `${item.name}: the recipe used ${withUnit(item.recipe_quantity ?? 0, item.recipe_unit)}, which can’t be ` +
      `turned into ${item.pantry_unit ?? 'your pantry’s unit'} for this item, so its amount was left as it was.`
    )
  }
  if (item.reason === 'quantity_unknown') {
    return `${item.name}: the recipe gives no amount, so it was left as it was.`
  }
  return null
}
