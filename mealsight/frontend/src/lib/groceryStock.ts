import { amountFields, blankAmount, type AmountDraft } from '@/lib/packageAmount'
import type { ConfirmItemInput, GroceryListItem, PantryItem } from '@/types/pantry'

/** What the user can correct before a bought line is written to the pantry. */
export interface StockDraft {
  quantity: string
  unit: string
  /** The size of one container, from the label (optional). */
  amount: AmountDraft
  /** What to do when the pantry already holds this item: add what was bought to it, or set it. */
  mode: 'add' | 'replace'
}

export interface StockPlan {
  draft: StockDraft
  /** Said beside the form: what was filled in and why, or what the user has to settle. */
  note: string | null
  /** The line cannot be turned into one pantry amount on its own: it needs the user's input. */
  needsInput: boolean
}

const lower = (unit: string | null | undefined): string => (unit ?? '').trim().toLowerCase()

/**
 * What to offer for a bought line. A line with one measure fills the quantity and unit as they are. A line with
 * two measures that were never combined ("1 cup plus 200 g") is NOT turned into one: nothing is converted, and
 * the user says what they bought. A line with no unit adopts the unit the pantry already counts the item in, said
 * out loud so it can be changed.
 */
export function stockPlanFor(item: GroceryListItem, pantry: PantryItem | undefined): StockPlan {
  const measures = item.quantities.filter((q) => q.quantity !== null)
  const base: StockDraft = { quantity: '', unit: '', amount: blankAmount(), mode: 'add' }
  if (measures.length > 1) {
    return {
      draft: base,
      needsInput: true,
      note: `This line has two measures that cannot be added (${item.quantity_text ?? item.name}). Enter what you bought as one amount.`,
    }
  }
  const one = measures[0]
  const draft: StockDraft = {
    ...base,
    quantity: one?.quantity != null ? String(one.quantity) : '',
    unit: one?.unit ?? '',
  }
  if (!draft.unit && pantry?.unit && one?.quantity != null) {
    return {
      draft: { ...draft, unit: pantry.unit },
      needsInput: false,
      note: `Your pantry counts ${item.name} in ${pantry.unit}, so that unit is filled in. Change it if you bought it another way.`,
    }
  }
  return { draft, needsInput: false, note: null }
}

/** The refusal the pantry is going to give, said before anything is sent. null when the units are compatible. */
export function unitMismatch(
  item: GroceryListItem,
  draft: StockDraft,
  pantry: PantryItem | undefined,
): string | null {
  if (!pantry || draft.mode === 'replace') return null
  const entered = lower(draft.unit)
  const held = lower(pantry.unit)
  if (
    entered &&
    held &&
    entered !== held &&
    draft.quantity.trim() !== '' &&
    pantry.quantity !== null
  ) {
    return `Your pantry counts ${item.name} in ${pantry.unit} and this is ${draft.unit.trim()}. The pantry does not convert between them: change the unit so they match, or choose Replace.`
  }
  return null
}

/** Error text for a draft that cannot be sent, or null. */
export function stockDraftError(draft: StockDraft): string | null {
  if (draft.quantity.trim() !== '') {
    const n = Number(draft.quantity)
    if (Number.isNaN(n) || n <= 0)
      return 'The quantity must be more than 0. Leave it blank if you don’t know it.'
  }
  if (
    draft.amount.size.trim() !== '' &&
    (Number.isNaN(Number(draft.amount.size)) || Number(draft.amount.size) <= 0)
  )
    return 'The amount in each must be more than 0. Leave it blank if you don’t know it.'
  return null
}

/** The body sent to the one pantry add path. Category is left for the server to work out from the name. */
export function toConfirmItem(item: GroceryListItem, draft: StockDraft): ConfirmItemInput {
  return {
    name: item.name,
    quantity: draft.quantity.trim() === '' ? null : Number(draft.quantity),
    unit: draft.unit.trim() || null,
    category: 'auto',
    mode: draft.mode,
    ...amountFields(draft.amount),
  }
}
