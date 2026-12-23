import type { GroceryListItem } from '@/types/pantry'

/**
 * What a grocery line says. The server words the quantities (mealsight/pantry/quantity_display.py); a list saved
 * before that existed has only the raw totals, which are joined plainly ("potato - 1 cup plus 200 g"), units in
 * lower case. First letter capitalised, nothing else: "212 g butter" stays as it is.
 */
/**
 * The amount alone, for showing beside a name that is displayed on its own ("5 units", "2", "340 g"). The server
 * words it (amount_text); a list saved before that existed has only the raw totals, which are joined plainly.
 * Null when no amount was stated.
 */
export function groceryAmountText(item: GroceryListItem): string | null {
  if (item.amount_text) return item.amount_text
  const parts = item.quantities
    .filter((q) => q.quantity !== null)
    .map((q) => `${q.quantity}${q.unit ? ` ${q.unit.toLowerCase()}` : ''}`)
  return parts.length > 0 ? parts.join(' plus ') : null
}

export function groceryLineText(item: GroceryListItem): string {
  let text = item.name
  if (item.quantity_text) {
    text = item.quantity_text
  } else {
    const parts = item.quantities
      .filter((q) => q.quantity !== null)
      .map((q) => `${q.quantity}${q.unit ? ` ${q.unit.toLowerCase()}` : ''}`)
    if (parts.length > 0) text = `${item.name} - ${parts.join(' plus ')}`
  }
  return text.charAt(0).toUpperCase() + text.slice(1)
}
