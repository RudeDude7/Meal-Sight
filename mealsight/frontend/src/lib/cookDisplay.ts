import type { DeductedIngredient, SkippedIngredient } from '@/types/cook'

function withUnit(quantity: number, unit: string | null | undefined): string {
  return unit ? `${quantity} ${unit}` : `${quantity}`
}

/** "egg: 10 → 8", plus how short the pantry was when the recipe wanted more than it held. */
export function deductedLine(item: DeductedIngredient): string {
  const base = `${item.name}: ${item.before} → ${item.after}${item.unit ? ` ${item.unit}` : ''}`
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
  if (item.reason === 'quantity_unknown') {
    return `${item.name}: the recipe gives no amount, so it was left as it was.`
  }
  return null
}
