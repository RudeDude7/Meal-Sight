import { useEffect, useState } from 'react'

import { getSizeUnits } from '@/api/pantry'
import { ApiError } from '@/api/client'
import { AmountFields } from '@/components/pantry/AmountFields'
import { ExpiryEditor } from '@/components/pantry/ExpiryEditor'
import { RecipesUsing } from '@/components/pantry/RecipesUsing'
import { Button } from '@/components/primitives/Button'
import { FillBar } from '@/components/primitives/FillBar'
import { Stamp } from '@/components/primitives/Stamp'
import { Ticket } from '@/components/primitives/Ticket'
import { Well } from '@/components/primitives/Well'
import { PANTRY_CATEGORIES } from '@/lib/pantryCategories'
import { describeExpiry, isExpired } from '@/lib/expiry'
import { expiryChangesFrom, expiryDraftFrom, type ExpiryDraft } from '@/lib/expiryDraft'
import { formatCount, isCountUnit } from '@/lib/countText'
import { amountError, fullnessView, type AmountDraft } from '@/lib/packageAmount'
import { sizeUnitWarning } from '@/lib/sizeUnitFit'
import type { SizeUnitFit } from '@/types/pantry'
import { daysSinceLastSeen, isStale } from '@/lib/pantryStatus'
import {
  itemLabel,
  type ExpiringItem,
  type PantryEditChanges,
  type PantryItem,
} from '@/types/pantry'

interface PantryItemRowProps {
  item: PantryItem
  /** Matched from GET /api/pantry/expiring by canonical name, when this item is on that list at all. */
  expiring: ExpiringItem | undefined
  /** Omit both to render the row without a selection checkbox (the expired panel). */
  selected?: boolean
  onSelectedChange?: (item: PantryItem, selected: boolean) => void
  /** Sets absolute values on this row. Rejects with an ApiError whose message says what was wrong. */
  onEdit: (item: PantryItem, changes: PantryEditChanges) => Promise<void>
  onRemove: (item: PantryItem) => Promise<void>
  /**
   * Throws an expired item out in one click: logs it as wasted (reason "expired") and removes it through the
   * existing log_waste tool (api/waste.ts, mealsight.pantry.waste). Its insight text is the parent's concern:
   * the row unmounts the moment the parent reloads.
   */
  onWaste: (item: PantryItem) => Promise<void>
  /**
   * Which days of the plan(s) held in this browser use this item: asked while the confirm is on screen, so the
   * answer is part of the decision. Empty when none does, or when there is no plan to check.
   */
  planImpactFor?: (item: PantryItem) => Promise<string[]>
}

function amountDraftFrom(item: PantryItem): AmountDraft {
  return item.package_amount != null && item.package_unit
    ? { size: String(item.package_amount), unit: item.package_unit }
    : { size: '', unit: 'g' }
}

function leftDraftFrom(item: PantryItem): string {
  return item.remaining_amount != null ? String(Number(item.remaining_amount.toFixed(1))) : ''
}

/** Only what changed: giving an amount starts tracking it, blanking the size stops it. */
function amountChanges(
  item: PantryItem,
  draft: AmountDraft,
  left: number | null,
  restated = false,
): PantryEditChanges {
  const before = amountDraftFrom(item)
  const sizeBlank = draft.size.trim() === ''
  if (sizeBlank) return item.package_amount != null ? { package_amount: null } : {}
  // Containers of different sizes hold an average: typing the size, even the same number, states what they are.
  const unchanged =
    !restated &&
    before.size === draft.size &&
    before.unit === draft.unit &&
    leftDraftFrom(item) === (left === null ? '' : String(left))
  if (unchanged) return {}
  return {
    package_amount: Number(draft.size),
    package_amount_unit: draft.unit,
    ...(left !== null ? { remaining_amount: left } : {}),
  }
}

function formatQuantity(item: PantryItem): string | null {
  if (item.quantity === null) return null
  // Containers of different sizes have no true count: only what is left (the fullness line) is shown.
  if (item.sizes_differ) return null
  // The server says how it reads ("1 bunch", "2 bunches"); the rest is only for a payload that lacks it.
  if (item.quantity_text) return item.quantity_text
  // A count reads in eighths, like a recipe: cooking a quarter of a tomato leaves "4 3/4", not "4.75".
  if (isCountUnit(item.unit))
    return `${formatCount(item.quantity)}${item.unit ? ` ${item.unit}` : ''}`
  return `${Number.isInteger(item.quantity) ? item.quantity : item.quantity.toFixed(2)}${item.unit ? ` ${item.unit}` : ''}`
}

/**
 * One pantry row: a compact Ticket with a selection checkbox. Expiry is this page's reason to exist, so the state
 * pattern is a fixed priority: EXPIRED (negative) beats EXPIRING (active) beats STALE (info) beats a plain fresh
 * item with no Stamp. Expired and expiring come from the real backend list (GET /api/pantry/expiring), stale from
 * last_seen_date (src/lib/pantryStatus.ts).
 *
 * The expiry line says where its date came from: a date typed from the pack is shown as a date with a "date on
 * pack" Stamp; one worked out from a manufacture date shows both facts; an estimate is shown as "~5d left
 * (estimated)" in the quiet tertiary colour with the date it assumes. "Throw out" is one click, because an
 * expired item has already been judged; it goes through the existing log_waste tool.
 *
 * "Edit" turns the row into a form for every field (name, quantity, unit, category) and saves absolute values. An
 * item whose quantity vision could not read shows "quantity unknown" instead of a blank, and can be given a
 * quantity or removed like any other. "Throw out" appears only on an EXPIRED item: it records WHY, which is what
 * feeds get_waste_stats' insights, where Remove just deletes.
 */
export function PantryItemRow({
  item,
  expiring,
  selected = false,
  onSelectedChange,
  onEdit,
  onRemove,
  onWaste,
  planImpactFor,
}: PantryItemRowProps) {
  const [editing, setEditing] = useState(false)
  const label = itemLabel(item)
  const [nameDraft, setNameDraft] = useState(label)
  const [quantityDraft, setQuantityDraft] = useState(
    item.quantity === null ? '' : String(item.quantity),
  )
  const [unitDraft, setUnitDraft] = useState(item.unit ?? '')
  const [categoryDraft, setCategoryDraft] = useState(item.category)
  const [expiryDraft, setExpiryDraft] = useState<ExpiryDraft>(() => expiryDraftFrom(item))
  const [amountDraft, setAmountDraft] = useState<AmountDraft>(() => amountDraftFrom(item))
  const [leftDraft, setLeftDraft] = useState(() => leftDraftFrom(item))
  const [sizeTouched, setSizeTouched] = useState(false)
  // True once the person has typed in "Left now": until then it follows containers x size.
  const [leftTouched, setLeftTouched] = useState(false)
  // Which of g and ml the recipes can be drawn from this row in, asked once a size is being typed.
  const [fit, setFit] = useState<SizeUnitFit | null>(null)
  const sizing = editing && amountDraft.size.trim() !== ''
  useEffect(() => {
    if (!sizing) return
    const controller = new AbortController()
    getSizeUnits(item.id, controller.signal)
      .then(setFit)
      .catch(() => setFit(null))
    return () => controller.abort()
  }, [sizing, item.id])
  const [saving, setSaving] = useState(false)
  const [editError, setEditError] = useState<string | null>(null)
  const [confirmingRemove, setConfirmingRemove] = useState(false)
  // "Throw out" stays one click unless a plan day uses the item: then it asks, in the same words as Remove.
  const [confirmingThrow, setConfirmingThrow] = useState(false)
  const [impact, setImpact] = useState<string[]>([])
  const [checkingImpact, setCheckingImpact] = useState(false)
  const [removing, setRemoving] = useState(false)
  const [wasting, setWasting] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)

  const sizeWarning = sizing
    ? sizeUnitWarning(fit, amountDraft.unit, {
        name: label,
        tracked: item.package_amount != null,
        currentUnit: item.package_unit ?? null,
      })
    : null
  const stale = isStale(item.last_seen_date)
  const expired = isExpired(item)
  const expiringSoon = expiring !== undefined && !expired
  const expiry = describeExpiry(item)
  const onPack = item.expiry_source !== 'estimated'
  const busy = saving || removing || wasting
  const quantityText = formatQuantity(item)
  const fullness = fullnessView(item)
  // "Left now" is the TOTAL across every container, in the unit chosen for the size. When the row is not tracked
  // yet and it has not been typed in, it shows what containers x size comes to, so it is never asked for.
  const containersNow = quantityDraft.trim() === '' ? 1 : Number(quantityDraft)
  const sizeNow = Number(amountDraft.size)
  const defaultLeft =
    Number.isFinite(containersNow) && containersNow > 0 && Number.isFinite(sizeNow) && sizeNow > 0
      ? String(Number((containersNow * sizeNow).toFixed(2)))
      : ''
  const leftShown = leftTouched || item.package_amount != null ? leftDraft : defaultLeft
  const leftHint =
    containersNow > 1
      ? `All ${containersNow} together, not each. ${leftTouched || item.package_amount != null ? '' : `Filled in as ${containersNow} × ${amountDraft.size} ${amountDraft.unit}; change it if some is used.`}`.trim()
      : leftTouched || item.package_amount != null
        ? 'What is left of it.'
        : 'Filled in as the full amount; change it if some is used.'

  function startEditing(): void {
    setNameDraft(label)
    setQuantityDraft(item.quantity === null ? '' : String(item.quantity))
    setUnitDraft(item.unit ?? '')
    setCategoryDraft(item.category)
    setExpiryDraft(expiryDraftFrom(item))
    setAmountDraft(amountDraftFrom(item))
    setLeftDraft(leftDraftFrom(item))
    setSizeTouched(false)
    setLeftTouched(false)
    setEditError(null)
    setEditing(true)
  }

  async function handleSave(): Promise<void> {
    const changes: PantryEditChanges = {}
    if (nameDraft.trim() !== label) changes.name = nameDraft.trim()
    const quantity = quantityDraft.trim() === '' ? null : Number(quantityDraft)
    if (quantity !== null && (Number.isNaN(quantity) || quantity <= 0)) {
      setEditError('Quantity must be more than 0. Leave it blank if you don’t know it.')
      return
    }
    if (quantity !== item.quantity) changes.quantity = quantity
    if ((unitDraft.trim() || null) !== item.unit) changes.unit = unitDraft.trim() || null
    if (categoryDraft !== item.category) changes.category = categoryDraft

    // Expiry: only what changed. "Estimated" means "no date of my own", which clears a printed or derived one.
    const expiry = expiryChangesFrom(expiryDraft, item)
    if (expiry.error) {
      setEditError(expiry.error)
      return
    }
    Object.assign(changes, expiry.changes)

    const amountProblem = amountError(amountDraft)
    if (amountProblem) {
      setEditError(amountProblem)
      return
    }
    // An untouched "Left now" on a row that is not tracked yet is just the default (all of it): nothing to send.
    const leftText = leftTouched || item.package_amount != null ? leftDraft : ''
    const left = leftText.trim() === '' ? null : Number(leftText)
    if (left !== null && (Number.isNaN(left) || left <= 0)) {
      setEditError('What is left must be more than 0. Remove the item if it is all gone.')
      return
    }
    Object.assign(
      changes,
      amountChanges(item, amountDraft, left, sizeTouched && !!item.sizes_differ),
    )

    if (Object.keys(changes).length === 0) {
      setEditing(false)
      return
    }
    setSaving(true)
    setEditError(null)
    try {
      await onEdit(item, changes)
      setEditing(false)
    } catch (err) {
      setEditError(err instanceof ApiError ? err.message : 'Could not save this change.')
    } finally {
      setSaving(false)
    }
  }

  async function handleConfirmRemove(): Promise<void> {
    setRemoving(true)
    setActionError(null)
    try {
      await onRemove(item)
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : 'Could not remove this item.')
    } finally {
      setRemoving(false)
      setConfirmingRemove(false)
    }
  }

  async function checkImpact(): Promise<string[]> {
    setImpact([])
    setCheckingImpact(true)
    try {
      const lines = planImpactFor ? await planImpactFor(item) : []
      setImpact(lines)
      return lines
    } finally {
      setCheckingImpact(false)
    }
  }

  function startRemove(): void {
    setConfirmingRemove(true)
    void checkImpact()
  }

  async function startThrowOut(): Promise<void> {
    setActionError(null)
    setWasting(true)
    const lines = await checkImpact()
    setWasting(false)
    if (lines.length > 0) {
      setConfirmingThrow(true)
      return
    }
    await handleThrowOut()
  }

  async function handleThrowOut(): Promise<void> {
    setWasting(true)
    setActionError(null)
    try {
      await onWaste(item)
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : 'Could not log this item as wasted.')
    } finally {
      setWasting(false)
      setConfirmingThrow(false)
    }
  }

  const fieldClass =
    'rounded-sm border border-ink-900/10 bg-paper-raised px-3 py-2 text-body-lg text-ink-900'

  if (editing) {
    return (
      <Ticket padding="compact">
        <Well className="flex flex-col gap-3 p-4">
          <div className="flex flex-wrap items-end gap-3">
            <label className="flex flex-col gap-1">
              <span className="text-label text-ink-600">Item</span>
              <input
                type="text"
                value={nameDraft}
                onChange={(event) => setNameDraft(event.target.value)}
                disabled={saving}
                className={`${fieldClass} w-56`}
                aria-label={`Name for ${label}`}
              />
            </label>
            <label className="flex flex-col gap-1">
              <span className="text-label text-ink-600">Quantity</span>
              <input
                type="number"
                min={0}
                step="any"
                value={quantityDraft}
                onChange={(event) => setQuantityDraft(event.target.value)}
                placeholder="unknown"
                disabled={saving}
                className={`${fieldClass} w-24 font-mono`}
                aria-label={`Quantity for ${label}`}
              />
            </label>
            <label className="flex flex-col gap-1">
              <span className="text-label text-ink-600">Unit</span>
              <input
                type="text"
                value={unitDraft}
                onChange={(event) => setUnitDraft(event.target.value)}
                placeholder="optional"
                disabled={saving}
                className={`${fieldClass} w-24`}
                aria-label={`Unit for ${label}`}
              />
            </label>
            <label className="flex flex-col gap-1">
              <span className="text-label text-ink-600">Category</span>
              <select
                value={categoryDraft}
                onChange={(event) => setCategoryDraft(event.target.value)}
                disabled={saving}
                className={fieldClass}
                aria-label={`Category for ${label}`}
              >
                {PANTRY_CATEGORIES.map((cat) => (
                  <option key={cat} value={cat}>
                    {cat}
                  </option>
                ))}
              </select>
            </label>
            <div className="flex items-center gap-2">
              <Button variant="secondary" onClick={() => void handleSave()} disabled={saving}>
                {saving ? 'Saving…' : 'Save'}
              </Button>
              <Button variant="ghost" onClick={() => setEditing(false)} disabled={saving}>
                Cancel
              </Button>
            </div>
          </div>
          <div className="flex flex-wrap items-end gap-3">
            <AmountFields
              draft={amountDraft}
              onChange={(next) => {
                setAmountDraft(next)
                setSizeTouched(true)
              }}
              disabled={saving}
              label={label}
              heading="Amount in each"
            />
            {amountDraft.size.trim() !== '' && (
              <label className="flex flex-col gap-1">
                <span className="text-label text-ink-600">
                  {`Left now, in total (${amountDraft.unit})`}
                </span>
                <input
                  type="number"
                  min={0}
                  step="any"
                  value={leftShown}
                  onChange={(event) => {
                    setLeftTouched(true)
                    setLeftDraft(event.target.value)
                  }}
                  disabled={saving}
                  className={`${fieldClass} w-28 font-mono`}
                  aria-label={`Amount left for ${label}`}
                />
                <span className="text-label text-steel-400">{leftHint}</span>
              </label>
            )}
          </div>
          {item.sizes_differ && (
            <p className="text-label text-ink-600">
              These containers were different sizes, so the size shown is an average. Enter the real
              size to replace it.
            </p>
          )}
          {sizeWarning && (
            <p role="status" className="text-label text-ink-600">
              {sizeWarning}
            </p>
          )}
          <ExpiryEditor
            draft={expiryDraft}
            onChange={setExpiryDraft}
            disabled={saving}
            label={label}
          />
          <p className="text-label text-steel-400">
            Renaming changes its category, shelf life and recipe matching, and merges it into an
            existing item of that name.
          </p>
          {editError && <p className="text-label text-signal-negative">{editError}</p>}
        </Well>
      </Ticket>
    )
  }

  return (
    <Ticket padding="compact">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-start gap-3">
          {onSelectedChange && (
            <input
              type="checkbox"
              checked={selected}
              onChange={(event) => onSelectedChange(item, event.target.checked)}
              disabled={busy}
              className="mt-1.5 h-4 w-4 accent-ink-900"
              aria-label={`Select ${label}`}
            />
          )}
          <div className="flex flex-col gap-1">
            <div className="flex flex-wrap items-center gap-2">
              <span
                className={`text-body-lg text-ink-900${item.display_name ? '' : ' capitalize'}`}
              >
                {label}
              </span>
              {expired && <Stamp signal="negative">expired</Stamp>}
              {expiringSoon && <Stamp signal="active">expiring soon</Stamp>}
              {onPack && (
                <Stamp signal="positive">
                  {item.expiry_source === 'printed' ? 'date on pack' : 'from made date'}
                </Stamp>
              )}
              {!expiring && !expired && stale && <Stamp signal="info">unsure if still have</Stamp>}
            </div>
            <p className="text-label text-steel-400">{item.category}</p>
            {fullness && (
              <div className="w-56" data-testid="fullness">
                <FillBar value={fullness.fraction} label={fullness.text} />
                <p className="mt-1 text-label text-steel-400">{fullness.text}</p>
              </div>
            )}
            {item.vision_uncertain === true && item.vision_text && (
              <p className="text-label text-steel-400" data-testid="vision-text">
                Vision wrote “{item.vision_text}”
              </p>
            )}
            {/* The expiry line says where the date came from: what the pack says, or a guess. */}
            <p
              className={['text-label', onPack ? 'font-mono text-ink-900' : 'text-steel-400'].join(
                ' ',
              )}
              data-testid="expiry-line"
              data-expiry-source={item.expiry_source}
              title={expiry.hint ?? undefined}
            >
              {expiry.headline}
            </p>
            {expiry.detail && <p className="text-label text-steel-400">{expiry.detail}</p>}
            {/* The backend's own real suggested_action copy, never rewritten here. */}
            {expiring && <p className="text-label text-ink-600">{expiring.suggested_action}</p>}
            {/* Only for food that is still good: an expired item is thrown out, not cooked. */}
            {expiringSoon && <RecipesUsing name={item.name} label={label} />}
            {!expiring && !expired && stale && (
              <p className="text-label text-signal-info">
                Not seen in the pantry for {daysSinceLastSeen(item.last_seen_date)} days — worth
                checking it's still there.
              </p>
            )}
            {actionError && <p className="text-label text-signal-negative">{actionError}</p>}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {quantityText !== null ? (
            <span className="font-mono text-body-lg tabular-nums text-ink-900">{quantityText}</span>
          ) : item.sizes_differ ? null : (
            <span className="font-mono text-label text-steel-400">quantity unknown</span>
          )}

          {!confirmingRemove && !confirmingThrow && (
            <Button variant="ghost" onClick={startEditing} disabled={busy}>
              Edit
            </Button>
          )}

          {expired && !confirmingRemove && !confirmingThrow && (
            <Button
              variant="secondary"
              className="border-signal-negative text-signal-negative hover:bg-signal-negative/10"
              onClick={() => void startThrowOut()}
              disabled={busy}
            >
              {wasting ? (checkingImpact ? 'Checking your plan…' : 'Throwing out…') : 'Throw out'}
            </Button>
          )}

          {confirmingThrow && (
            <div className="flex flex-col gap-1" data-testid="throw-confirm">
              <div className="flex items-center gap-2">
                <span className="text-label text-ink-600">{`Throw out ${label}?`}</span>
                <Button
                  variant="secondary"
                  className="border-signal-negative text-signal-negative hover:bg-signal-negative/10"
                  onClick={() => void handleThrowOut()}
                  disabled={wasting}
                >
                  {wasting ? 'Throwing out…' : 'Yes, throw out'}
                </Button>
                <Button
                  variant="ghost"
                  onClick={() => setConfirmingThrow(false)}
                  disabled={wasting}
                >
                  Cancel
                </Button>
              </div>
              {impact.map((line) => (
                <p key={line} className="text-label text-ink-900" data-testid="plan-impact">
                  {line}
                </p>
              ))}
            </div>
          )}

          {!confirmingRemove && !confirmingThrow ? (
            <Button
              variant="ghost"
              className="text-signal-negative hover:text-signal-negative"
              onClick={startRemove}
              disabled={busy}
            >
              Remove
            </Button>
          ) : confirmingRemove ? (
            <div className="flex flex-col gap-1" data-testid="remove-confirm">
              <div className="flex items-center gap-2">
                <span className="text-label text-ink-600">{`Remove ${label}?`}</span>
                <Button
                  variant="secondary"
                  className="border-signal-negative text-signal-negative hover:bg-signal-negative/10"
                  onClick={() => void handleConfirmRemove()}
                  disabled={removing || checkingImpact}
                >
                  {removing ? 'Removing…' : 'Yes, remove'}
                </Button>
                <Button
                  variant="ghost"
                  onClick={() => setConfirmingRemove(false)}
                  disabled={removing}
                >
                  Cancel
                </Button>
              </div>
              {checkingImpact && <p className="text-label text-steel-400">Checking your plan…</p>}
              {impact.map((line) => (
                <p key={line} className="text-label text-ink-900" data-testid="plan-impact">
                  {line}
                </p>
              ))}
            </div>
          ) : null}
        </div>
      </div>
    </Ticket>
  )
}
