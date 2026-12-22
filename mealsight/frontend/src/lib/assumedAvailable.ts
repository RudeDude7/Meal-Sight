/**
 * Water and ice are assumed to be on hand, so they are never something to buy. The server tags them
 * (`assumed_available`, from mealsight/pantry/assumed_available.py) and keeps them in the data; this is the ONE place
 * the page reads that tag. Every list a person reads or takes away (the Grocery page, the plan's shopping list, the
 * copied text, the recommendation's missing list) filters through here, so they cannot disagree.
 */
export interface MaybeAssumed {
  assumed_available?: boolean
}

/** True for a line worth showing as something to buy. */
export const isShoppable = (item: MaybeAssumed): boolean => item.assumed_available !== true

export function shoppable<T extends MaybeAssumed>(items: readonly T[]): T[] {
  return items.filter(isShoppable)
}

/** The sections with the assumed-available lines taken out, and any section left empty dropped. */
export function shoppableSections<S extends { items: readonly MaybeAssumed[] }>(
  sections: readonly S[],
): S[] {
  return sections
    .map((section) => ({ ...section, items: shoppable(section.items) }))
    .filter((section) => section.items.length > 0)
}
