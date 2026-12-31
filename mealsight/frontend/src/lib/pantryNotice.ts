import { countNoun } from '@/lib/plurals'
import type { PantryUpdateSummary } from '@/types/recommendation'

const items = (n: number): string => countNoun(n, 'item')

/**
 * What to tell the user after a run that read a photo: how many items it wrote to the pantry. New rows and
 * quantity updates are different things and are said separately. Null when the photo wrote nothing (a text-only
 * run, or a photo with nothing identified), so nothing is claimed that did not happen.
 */
export function describePantryUpdate(
  update: PantryUpdateSummary | null | undefined,
): string | null {
  if (!update || (update.added_count === 0 && update.updated_count === 0)) return null
  const added =
    update.added_count > 0
      ? `Added ${items(update.added_count)} from your photo to your pantry`
      : null
  const updated =
    update.updated_count > 0
      ? `${update.added_count > 0 ? 'updated' : 'Updated'} ${items(update.updated_count)} you already had`
      : null
  const rounded = (update.rounded ?? []).map(
    (r) => ` The photo showed ${r.from} ${r.name}; it is used whole, so ${r.to} was recorded.`,
  )
  return `${[added, updated].filter(Boolean).join(' and ')}.${rounded.join('')}`
}

/** Shown beside the photo and voice inputs. Short and factual: what can go wrong, and where to fix it. */
export const INPUT_ACCURACY_NOTE = 'An AI reads photos and voice memos and can misidentify items.'
