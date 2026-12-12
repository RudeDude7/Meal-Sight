import { useState } from 'react'

import { ApiError } from '@/api/client'
import { Button } from '@/components/primitives/Button'
import { Stamp } from '@/components/primitives/Stamp'
import { Ticket } from '@/components/primitives/Ticket'
import { Well } from '@/components/primitives/Well'
import { PANTRY_CATEGORIES } from '@/lib/pantryCategories'
import { describeExpiry, isExpired } from '@/lib/expiry'
import { daysSinceLastSeen, isStale } from '@/lib/pantryStatus'
import type { ExpiringItem, PantryEditChanges, PantryItem } from '@/types/pantry'

type ExpiryMode = 'estimated' | 'printed' | 'derived'
const DURATION_UNITS = ['days', 'weeks', 'months', 'years'] as const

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
}

function formatQuantity(item: PantryItem): string | null {
  if (item.quantity === null) return null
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
}: PantryItemRowProps) {
  const [editing, setEditing] = useState(false)
  const [nameDraft, setNameDraft] = useState(item.name)
  const [quantityDraft, setQuantityDraft] = useState(
    item.quantity === null ? '' : String(item.quantity),
  )
  const [unitDraft, setUnitDraft] = useState(item.unit ?? '')
  const [categoryDraft, setCategoryDraft] = useState(item.category)
  const [expiryMode, setExpiryMode] = useState<ExpiryMode>(item.expiry_source)
  const [printedDraft, setPrintedDraft] = useState(
    item.expiry_source === 'printed' ? (item.expiry_date ?? '') : '',
  )
  const [madeDraft, setMadeDraft] = useState(item.manufactured_date ?? '')
  const [durationValueDraft, setDurationValueDraft] = useState(
    item.duration_value === null ? '' : String(item.duration_value),
  )
  const [durationUnitDraft, setDurationUnitDraft] = useState(item.duration_unit ?? 'months')
  const [saving, setSaving] = useState(false)
  const [editError, setEditError] = useState<string | null>(null)
  const [confirmingRemove, setConfirmingRemove] = useState(false)
  const [removing, setRemoving] = useState(false)
  const [wasting, setWasting] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)

  const stale = isStale(item.last_seen_date)
  const expired = isExpired(item)
  const expiringSoon = expiring !== undefined && !expired
  const expiry = describeExpiry(item)
  const onPack = item.expiry_source !== 'estimated'
  const busy = saving || removing || wasting
  const quantityText = formatQuantity(item)

  function startEditing(): void {
    setNameDraft(item.name)
    setQuantityDraft(item.quantity === null ? '' : String(item.quantity))
    setUnitDraft(item.unit ?? '')
    setCategoryDraft(item.category)
    setExpiryMode(item.expiry_source)
    setPrintedDraft(item.expiry_source === 'printed' ? (item.expiry_date ?? '') : '')
    setMadeDraft(item.manufactured_date ?? '')
    setDurationValueDraft(item.duration_value === null ? '' : String(item.duration_value))
    setDurationUnitDraft(item.duration_unit ?? 'months')
    setEditError(null)
    setEditing(true)
  }

  async function handleSave(): Promise<void> {
    const changes: PantryEditChanges = {}
    if (nameDraft.trim() !== item.name) changes.name = nameDraft.trim()
    const quantity = quantityDraft.trim() === '' ? null : Number(quantityDraft)
    if (quantity !== null && (Number.isNaN(quantity) || quantity <= 0)) {
      setEditError('Quantity must be more than 0. Leave it blank if you don’t know it.')
      return
    }
    if (quantity !== item.quantity) changes.quantity = quantity
    if ((unitDraft.trim() || null) !== item.unit) changes.unit = unitDraft.trim() || null
    if (categoryDraft !== item.category) changes.category = categoryDraft

    // Expiry: only send what changed. "estimated" means "no date of my own", which clears a printed or derived one.
    if (expiryMode === 'estimated') {
      if (item.expiry_source !== 'estimated') changes.expiry_date = null
    } else if (expiryMode === 'printed') {
      if (!printedDraft) {
        setEditError('Enter the expiry date printed on the pack, or choose "Estimated".')
        return
      }
      if (item.expiry_source !== 'printed' || printedDraft !== item.expiry_date) {
        changes.expiry_date = printedDraft
      }
    } else {
      const duration = Number(durationValueDraft)
      if (!madeDraft || !Number.isInteger(duration) || duration < 1) {
        setEditError('Enter the date it was made and how long it lasts, as a whole number.')
        return
      }
      const same =
        item.expiry_source === 'derived' &&
        madeDraft === item.manufactured_date &&
        duration === item.duration_value &&
        durationUnitDraft === item.duration_unit
      if (!same) {
        changes.manufactured_date = madeDraft
        changes.duration_value = duration
        changes.duration_unit = durationUnitDraft
      }
    }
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

  async function handleThrowOut(): Promise<void> {
    setWasting(true)
    setActionError(null)
    try {
      await onWaste(item)
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : 'Could not log this item as wasted.')
    } finally {
      setWasting(false)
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
                aria-label={`Name for ${item.name}`}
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
                aria-label={`Quantity for ${item.name}`}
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
                aria-label={`Unit for ${item.name}`}
              />
            </label>
            <label className="flex flex-col gap-1">
              <span className="text-label text-ink-600">Category</span>
              <select
                value={categoryDraft}
                onChange={(event) => setCategoryDraft(event.target.value)}
                disabled={saving}
                className={fieldClass}
                aria-label={`Category for ${item.name}`}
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
            <label className="flex flex-col gap-1">
              <span className="text-label text-ink-600">Expiry</span>
              <select
                value={expiryMode}
                onChange={(event) => setExpiryMode(event.target.value as ExpiryMode)}
                disabled={saving}
                className={fieldClass}
                aria-label={`Expiry source for ${item.name}`}
              >
                <option value="estimated">Estimated (a guess from a table)</option>
                <option value="printed">Date printed on the pack</option>
                <option value="derived">Made on a date, lasts a set time</option>
              </select>
            </label>
            {expiryMode === 'printed' && (
              <label className="flex flex-col gap-1">
                <span className="text-label text-ink-600">Expiry date</span>
                <input
                  type="date"
                  value={printedDraft}
                  onChange={(event) => setPrintedDraft(event.target.value)}
                  disabled={saving}
                  className={`${fieldClass} font-mono`}
                  aria-label={`Expiry date for ${item.name}`}
                />
              </label>
            )}
            {expiryMode === 'derived' && (
              <>
                <label className="flex flex-col gap-1">
                  <span className="text-label text-ink-600">Made on</span>
                  <input
                    type="date"
                    value={madeDraft}
                    onChange={(event) => setMadeDraft(event.target.value)}
                    disabled={saving}
                    className={`${fieldClass} font-mono`}
                    aria-label={`Manufacture date for ${item.name}`}
                  />
                </label>
                <label className="flex flex-col gap-1">
                  <span className="text-label text-ink-600">Lasts</span>
                  <input
                    type="number"
                    min={1}
                    step={1}
                    value={durationValueDraft}
                    onChange={(event) => setDurationValueDraft(event.target.value)}
                    disabled={saving}
                    className={`${fieldClass} w-20 font-mono`}
                    aria-label={`Duration for ${item.name}`}
                  />
                </label>
                <select
                  value={durationUnitDraft}
                  onChange={(event) => setDurationUnitDraft(event.target.value)}
                  disabled={saving}
                  className={fieldClass}
                  aria-label={`Duration unit for ${item.name}`}
                >
                  {DURATION_UNITS.map((unit) => (
                    <option key={unit} value={unit}>
                      {unit}
                    </option>
                  ))}
                </select>
              </>
            )}
          </div>
          <p className="text-label text-steel-400">
            Renaming sets what the system treats this as: its category, shelf life and recipe
            matching follow the new name, and an item that already exists is merged into.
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
              aria-label={`Select ${item.name}`}
            />
          )}
          <div className="flex flex-col gap-1">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-body-lg capitalize text-ink-900">{item.name}</span>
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
          ) : (
            <span className="font-mono text-label text-steel-400">quantity unknown</span>
          )}

          {!confirmingRemove && (
            <Button variant="ghost" onClick={startEditing} disabled={busy}>
              Edit
            </Button>
          )}

          {expired && !confirmingRemove && (
            <Button
              variant="secondary"
              className="border-signal-negative text-signal-negative hover:bg-signal-negative/10"
              onClick={() => void handleThrowOut()}
              disabled={busy}
            >
              {wasting ? 'Throwing out…' : 'Throw out'}
            </Button>
          )}

          {!confirmingRemove ? (
            <Button
              variant="ghost"
              className="text-signal-negative hover:text-signal-negative"
              onClick={() => setConfirmingRemove(true)}
              disabled={busy}
            >
              Remove
            </Button>
          ) : (
            <div className="flex items-center gap-2">
              <span className="text-label text-ink-600">Remove this item?</span>
              <Button
                variant="secondary"
                className="border-signal-negative text-signal-negative hover:bg-signal-negative/10"
                onClick={() => void handleConfirmRemove()}
                disabled={removing}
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
          )}
        </div>
      </div>
    </Ticket>
  )
}
