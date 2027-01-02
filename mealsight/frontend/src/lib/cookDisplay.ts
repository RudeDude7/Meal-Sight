import { amountText } from '@/lib/plurals'
import { formatCount, isCountUnit } from '@/lib/countText'
import { canonicalUnit, isIndivisibleUnit } from '@/lib/unitWords'
import type { DeductedIngredient, SkippedIngredient } from '@/types/cook'

function withUnit(quantity: number, unit: string | null | undefined): string {
  return amountText(quantity, unit)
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
      ? `${item.name}: ${item.before_text ?? `${item.before} ${item.unit}`} → ${item.approximate ? 'about ' : ''}${item.after_text ?? `${item.after} ${item.unit}`}${containersLeft(item)}`
      : `${item.name}: ${say(item.before)} → ${item.used_up ? 'none left' : say(item.after)}`
  const whole = item.needed_exactly != null ? ` (${notSplitReason(item)})` : ''
  // A draw from a tracked container by a typical size: "about", with the way to correct it.
  const about = item.approximate
    ? ' (about: a typical size was used. Edit the amount in the Pantry if yours differs)'
    : ''
  if (item.short_by > 0) {
    return `${base}${whole}${about} (the recipe wanted ${withUnit(item.quantity_requested, item.unit)}, only ${withUnit(item.quantity_removed, item.unit)} was on hand)`
  }
  return `${base}${whole}${about}`
}

/** Why a whole one came off when the recipe wanted part of it: "the recipe needed 1/2; eggs are not split". */
export function notSplitReason(item: DeductedIngredient): string {
  return `the recipe needed ${formatCount(item.needed_exactly ?? 0)}; ${notSplitWords(item.name, item.unit)}`
}

/** "eggs are not split" / "a tin is used whole": what makes the whole one come off. */
export function notSplitWords(name: string, unit: string | null | undefined): string {
  if (isIndivisibleUnit(unit)) return `a ${canonicalUnit(unit)} is used whole`
  const n = name.toLowerCase()
  return n.endsWith('s')
    ? `${n} are not split`
    : `${/^[aeiou]/.test(n) ? 'an' : 'a'} ${n} is not split`
}

/** Lines for what was left alone because the quantity could not be subtracted honestly; none otherwise. */
export function notDeductedLine(item: SkippedIngredient): string | null {
  if (item.reason === 'unit_mismatch' && item.pantry_item_id !== undefined) {
    // The row has no container amount and one would let this come off: say so, the receipt offers the field.
    const unit = item.pantry_unit ?? 'container'
    return (
      `${item.name}: the recipe used ${withUnit(item.recipe_quantity ?? 0, item.recipe_unit)}, but your pantry ` +
      `has ${item.pantry_quantity ?? 1} ${unit} with no size, so nothing came off. Say how much is in each ${unit} ` +
      `and it will be taken off from your next cook.`
    )
  }
  if (item.reason === 'unit_mismatch') {
    return (
      `${item.name}: the recipe used ${withUnit(item.recipe_quantity ?? 0, item.recipe_unit)} but your pantry ` +
      `counts it in ${item.pantry_unit ?? 'no unit'}, so it was left as it was. Adjust it in the Pantry.`
    )
  }
  if (item.reason === 'cannot_convert') {
    return (
      `${item.name}: the recipe used ${withUnit(item.recipe_quantity ?? 0, item.recipe_unit)}, which can’t be ` +
      `turned into ${item.pantry_unit ?? 'your pantry’s unit'} for this item, so its amount was left as it was.` +
      (item.would_work_unit
        ? ` It could be turned into ${item.would_work_unit}: in the Pantry, set the size in ` +
          `${item.would_work_unit} and enter how much is left in ${item.would_work_unit}.`
        : '')
    )
  }
  if (item.reason === 'quantity_unknown') {
    return `${item.name}: the recipe gives no amount, so it was left as it was.`
  }
  return null
}

/**
 * When cooking a recipe the pantry mostly cannot supply asks for a confirmation first: MORE than this share of the
 * recipe's ingredient lines missing. It is the matcher's own floor read the other way: the system calls a recipe
 * cookable only when its pantry coverage is at least 0.5 (settings.min_ingredient_match), so a recipe with more than
 * half its lines missing is one the system itself would not have suggested. Below that, a plain warning before the
 * button is enough; above it the person is asked "cook anyway?", and is never refused (the pantry does not know
 * everything someone owns, and a meal cooked from what is in front of them is theirs to log).
 */
export const MOSTLY_MISSING_SHARE = 0.5

export function isMostlyMissing(missing: number, total: number | undefined): boolean {
  return total !== undefined && total > 0 && missing / total > MOSTLY_MISSING_SHARE
}
