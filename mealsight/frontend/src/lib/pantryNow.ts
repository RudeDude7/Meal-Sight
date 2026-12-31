import { amountText } from '@/lib/plurals'
import { itemLabel } from '@/types/pantry'
import { fullnessView } from '@/lib/packageAmount'
import type { DeductedIngredient } from '@/types/cook'
import type { PantryItem } from '@/types/pantry'

/** How a pantry row reads right now: what is left of its container, or its count with the unit. */
function holds(row: PantryItem): string {
  const view = fullnessView(row)
  if (view) return view.text
  if (row.quantity_text) return row.quantity_text
  if (row.quantity === null) return 'quantity unknown'
  return amountText(row.quantity, row.unit)
}

const same = (a: string, b: string): boolean => a.trim().toLowerCase() === b.trim().toLowerCase()

/**
 * What the pantry holds NOW for each line a cook took something off, one sentence each. A receipt describes a change
 * that happened once; this describes the present, and is what a second "cook this" shows when it only replays the
 * first (nothing was taken off the second time, so the old change must not be shown as if it were).
 */
export function pantryNowLines(deducted: DeductedIngredient[], rows: PantryItem[]): string[] {
  return deducted.map((line) => {
    const row = rows.find((r) => same(itemLabel(r), line.name) || same(r.name, line.name))
    if (row) return `${line.name}: ${holds(row)}`
    return `${line.name}: ${line.used_up ? 'none left' : 'no longer in your pantry'}`
  })
}
