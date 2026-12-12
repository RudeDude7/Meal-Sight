import type { PantryUpdateSummary } from '@/types/recommendation'

const items = (n: number): string => `${n} ${n === 1 ? 'item' : 'items'}`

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
  return `${[added, updated].filter(Boolean).join(' and ')}.`
}

/** Shown beside the photo and voice inputs. Short and factual: what can go wrong, and where to fix it. */
export const INPUT_ACCURACY_NOTE =
  'Photos and voice memos are read by an AI that can misidentify items.'
