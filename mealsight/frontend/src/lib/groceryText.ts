import { amountText } from '@/lib/plurals'
import type { GroceryListItem } from '@/types/pantry'

/**
 * What a grocery line says. The server words the quantities (mealsight/pantry/quantity_display.py); a list saved
 * before that existed has only the raw totals, which are joined plainly ("potato - 1 cup plus 200 g"), units in
 * lower case. First letter capitalised, nothing else: "212 g butter" stays as it is.
 */
/**
 * The amount alone, for showing beside a name that is displayed on its own ("5 units", "2", "340 g"). It is the
 * server's wording (amount_text) and nothing else: this file does not work amounts out from the raw totals, because
 * that is how "475 g" once read "100 g plus 0.375 kg". A line without one (a list not yet brought up to date, or a
 * line with no amount) has none, and the row falls back to the whole line the server also wrote (quantity_text).
 */
export function groceryAmountText(item: GroceryListItem): string | null {
  return item.amount_text ?? null
}

export function groceryLineText(item: GroceryListItem): string {
  let text = item.name
  if (item.quantity_text) {
    text = item.quantity_text
  } else {
    const parts = item.quantities
      .filter((q) => q.quantity !== null)
      .map((q) => amountText(q.quantity as number, q.unit?.toLowerCase()))
    if (parts.length > 0) text = `${item.name} - ${parts.join(' plus ')}`
  }
  return text.charAt(0).toUpperCase() + text.slice(1)
}
