import { expiryChangesFrom, expiryDraftFrom, type ExpiryDraft } from '@/lib/expiryDraft'
import { formatExpiryDate } from '@/lib/expiry'
import {
  amountError,
  amountFields,
  blankAmount,
  containerSizeUnit,
  type AmountDraft,
} from '@/lib/packageAmount'
import { PANTRY_CATEGORIES } from '@/lib/pantryCategories'
import type {
  ConfirmItemInput,
  ConfirmOutcome,
  ConfirmResult,
  ExistingStock,
  GroceryScan,
} from '@/types/pantry'

/** One item's editable form while the user is reviewing what vision proposed. */
export interface CaptureForm {
  key: string
  name: string
  /** Text, so "blank" (unknown) is representable. */
  quantity: string
  unit: string
  category: string
  /** What confirming does when the pantry already has this item. */
  mode: 'add' | 'replace'
  expiry: ExpiryDraft
  /** The size of one container, from the label; blank means no amount. */
  amount: AmountDraft
  existing: ExistingStock | null
  /** The name vision proposed, and what the pantry held under it: `existing` follows the name (see withName). */
  proposedName: string
  proposedExisting: ExistingStock | null
  /** "Estimated ~7 days (Dec 19, 2026)": shown beside the Estimated source, so nothing is silently assumed. */
  estimateHint: string | null
  /** Vision hedged ("meat likely pork"): the wording, not the unreliable confidence field, decides. */
  uncertain: boolean
  /** What vision wrote, sent back on confirm so the row keeps it and a rename can be remembered. */
  visionText: string | null
  visionConfidence: string | null
  /** Set when a remembered correction already changed the proposed name. */
  correctedFrom: string | null
  /** Why the last attempt to save this item failed. */
  error: string | null
}

let counter = 0
const nextKey = (): string => `capture-${(counter += 1)}`

/** An empty form, for an item vision missed. Every field is unknown until the user fills it in. */
export function blankForm(): CaptureForm {
  return {
    key: nextKey(),
    name: '',
    quantity: '',
    unit: '',
    category: 'other',
    mode: 'add',
    expiry: expiryDraftFrom(null),
    amount: blankAmount(),
    existing: null,
    proposedName: '',
    proposedExisting: null,
    estimateHint: null,
    uncertain: false,
    visionText: null,
    visionConfidence: null,
    correctedFrom: null,
    error: null,
  }
}

const sameName = (a: string, b: string): boolean =>
  a.trim().toLowerCase() === b.trim().toLowerCase()

/**
 * Rename a form. "Already in your pantry" is about the name vision proposed: once the user changes the name it is
 * no longer known what the pantry holds under the new one (the server works that out when it writes), so the line
 * goes away rather than describing the wrong item. Typing the proposed name back restores it.
 */
export function withName(form: CaptureForm, name: string): CaptureForm {
  const back = sameName(name, form.proposedName)
  return {
    ...form,
    name,
    existing: back ? form.proposedExisting : null,
    mode: back ? form.mode : 'add',
  }
}

/**
 * Where the size of one container starts: the size the pantry already holds this item in (another bag of the same
 * flour is the same size), else blank in the unit a container like this is usually measured in.
 */
function amountDraftFor(item: GroceryScan['items'][number]): AmountDraft {
  const held = item.existing
  if (held?.package_amount != null && held.package_unit) {
    return { size: String(held.package_amount), unit: held.package_unit }
  }
  return { size: '', unit: containerSizeUnit(item.unit) }
}

/** One form per item vision proposed, pre-filled with what it found and left blank where it found nothing. */
export function formsFromScan(scan: GroceryScan): CaptureForm[] {
  return scan.items.map((item) => ({
    key: nextKey(),
    name: item.name,
    quantity: item.quantity === null ? '' : String(item.quantity),
    unit: item.unit ?? '',
    category: (PANTRY_CATEGORIES as readonly string[]).includes(item.category)
      ? item.category
      : 'other',
    mode: 'add',
    expiry: expiryDraftFrom(null),
    amount: amountDraftFor(item),
    existing: item.existing,
    proposedName: item.name,
    proposedExisting: item.existing,
    estimateHint: `Estimated ~${item.estimated_shelf_days} days (${formatExpiryDate(item.estimated_expiry_date)})`,
    uncertain: item.uncertain === true || item.confidence === 'low',
    visionText: item.vision_text ?? null,
    visionConfidence: item.confidence,
    correctedFrom: item.corrected_from ?? null,
    error: null,
  }))
}

/** What is wrong with a form, in words, or null when it can be confirmed. */
export function validateForm(form: CaptureForm): string | null {
  if (form.name.trim() === '') return 'Give this item a name, or remove it.'
  if (form.quantity.trim() !== '') {
    const quantity = Number(form.quantity)
    if (Number.isNaN(quantity) || quantity <= 0) {
      return 'Quantity must be more than 0. Leave it blank if you don’t know it.'
    }
  }
  return amountError(form.amount) ?? expiryChangesFrom(form.expiry, null).error
}

/** The payload for one reviewed form. Blank quantity and unit stay null: unknown is not zero and not "1". */
export function toConfirmItem(form: CaptureForm): ConfirmItemInput {
  return {
    name: form.name.trim(),
    quantity: form.quantity.trim() === '' ? null : Number(form.quantity),
    unit: form.unit.trim() === '' ? null : form.unit.trim(),
    category: form.category,
    mode: form.existing === null ? 'add' : form.mode,
    vision_text: form.visionText,
    vision_confidence: form.visionConfidence,
    ...amountFields(form.amount),
    ...expiryChangesFrom(form.expiry, null).changes,
  }
}

/**
 * After a confirmation: the forms that were written are gone, and the ones that failed stay, each carrying the
 * reason. Outcomes line up with the forms that were sent, in order.
 */
export function applyOutcomes(forms: CaptureForm[], outcomes: ConfirmOutcome[]): CaptureForm[] {
  return forms
    .map((form, index) => ({ form, outcome: outcomes[index] }))
    .filter(({ outcome }) => outcome === undefined || outcome.status === 'failed')
    .map(({ form, outcome }) => ({ ...form, error: outcome?.error ?? form.error }))
}

const items = (n: number): string => `${n} ${n === 1 ? 'item' : 'items'}`

/** What a confirmation did, in words, and which items still need attention. */
export function describeConfirm(result: ConfirmResult): { text: string; lines: string[] } {
  const parts: string[] = []
  if (result.added_count > 0) parts.push(`added ${items(result.added_count)}`)
  if (result.increased_count > 0)
    parts.push(`added to ${items(result.increased_count)} you already had`)
  if (result.replaced_count > 0) parts.push(`reset the amount of ${items(result.replaced_count)}`)
  const done = parts.length === 0 ? 'Nothing was written' : `${parts.join(', ')}`
  const text = `${done.charAt(0).toUpperCase()}${done.slice(1)}.`
  const lines = result.outcomes
    .filter((outcome) => outcome.status === 'failed')
    .map((outcome) => `${outcome.name}: ${outcome.error ?? 'could not be added'}`)
  return { text, lines }
}
