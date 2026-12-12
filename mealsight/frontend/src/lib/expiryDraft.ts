import type { PantryEditChanges } from '@/types/pantry'

export type ExpiryMode = 'estimated' | 'printed' | 'derived'
export const DURATION_UNITS = ['days', 'weeks', 'months', 'years'] as const

/** The expiry controls' state: which source the date comes from, and the inputs for each. */
export interface ExpiryDraft {
  mode: ExpiryMode
  printed: string
  made: string
  durationValue: string
  durationUnit: string
}

/** What an existing item's expiry looks like as a draft (or the estimate, for something not yet saved). */
export function expiryDraftFrom(
  item: {
    expiry_source: ExpiryMode
    expiry_date: string | null
    manufactured_date: string | null
    duration_value: number | null
    duration_unit: string | null
  } | null,
): ExpiryDraft {
  if (!item) {
    return { mode: 'estimated', printed: '', made: '', durationValue: '', durationUnit: 'months' }
  }
  return {
    mode: item.expiry_source,
    printed: item.expiry_source === 'printed' ? (item.expiry_date ?? '') : '',
    made: item.manufactured_date ?? '',
    durationValue: item.duration_value === null ? '' : String(item.duration_value),
    durationUnit: item.duration_unit ?? 'months',
  }
}

type Original = Parameters<typeof expiryDraftFrom>[0]

/**
 * The expiry part of a save: only what changed relative to `original` (null for a brand-new item, where any date
 * the user gave is "a change"). "estimated" means "no date of my own": it clears a printed or derived one. An
 * incomplete draft returns an error naming what is missing, and no changes.
 */
export function expiryChangesFrom(
  draft: ExpiryDraft,
  original: Original,
): { changes: PantryEditChanges; error: string | null } {
  if (draft.mode === 'estimated') {
    const clears = original !== null && original.expiry_source !== 'estimated'
    return { changes: clears ? { expiry_date: null } : {}, error: null }
  }
  if (draft.mode === 'printed') {
    if (!draft.printed) {
      return {
        changes: {},
        error: 'Enter the expiry date printed on the pack, or choose "Estimated".',
      }
    }
    const same = original?.expiry_source === 'printed' && draft.printed === original.expiry_date
    return { changes: same ? {} : { expiry_date: draft.printed }, error: null }
  }
  const duration = Number(draft.durationValue)
  if (!draft.made || !Number.isInteger(duration) || duration < 1) {
    return {
      changes: {},
      error: 'Enter the date it was made and how long it lasts, as a whole number.',
    }
  }
  const same =
    original?.expiry_source === 'derived' &&
    draft.made === original.manufactured_date &&
    duration === original.duration_value &&
    draft.durationUnit === original.duration_unit
  return {
    changes: same
      ? {}
      : {
          manufactured_date: draft.made,
          duration_value: duration,
          duration_unit: draft.durationUnit,
        },
    error: null,
  }
}
