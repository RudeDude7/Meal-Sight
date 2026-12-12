import { useState } from 'react'

import { ApiError } from '@/api/client'
import { Button } from '@/components/primitives/Button'
import { Stamp } from '@/components/primitives/Stamp'
import { Ticket } from '@/components/primitives/Ticket'
import { Well } from '@/components/primitives/Well'
import { PANTRY_CATEGORIES } from '@/lib/pantryCategories'
import { daysSinceLastSeen, isStale } from '@/lib/pantryStatus'
import type { ExpiringItem, PantryEditChanges, PantryItem } from '@/types/pantry'

interface PantryItemRowProps {
  item: PantryItem
  /** Matched from GET /api/pantry/expiring by canonical name, when this item is on that list at all. */
  expiring: ExpiringItem | undefined
  selected: boolean
  onSelectedChange: (item: PantryItem, selected: boolean) => void
  /** Sets absolute values on this row. Rejects with an ApiError whose message says what was wrong. */
  onEdit: (item: PantryItem, changes: PantryEditChanges) => Promise<void>
  onRemove: (item: PantryItem) => Promise<void>
  /**
   * Logs the item as wasted (reason "expired") and deducts it from the pantry in the same call (api/waste.ts,
   * mealsight.pantry.waste). log_waste's own insight text is the parent's concern: it always removes the full
   * quantity, so this row unmounts the moment the parent reloads.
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
 * "Edit" turns the row into a form for every field (name, quantity, unit, category) and saves absolute values. An
 * item whose quantity vision could not read shows "quantity unknown" instead of a blank, and can be given a
 * quantity or removed like any other. "Throw out" appears only on an EXPIRED item: it records WHY, which is what
 * feeds get_waste_stats' insights, where Remove just deletes.
 */
export function PantryItemRow({
  item,
  expiring,
  selected,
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
  const [saving, setSaving] = useState(false)
  const [editError, setEditError] = useState<string | null>(null)
  const [confirmingRemove, setConfirmingRemove] = useState(false)
  const [removing, setRemoving] = useState(false)
  const [confirmingWaste, setConfirmingWaste] = useState(false)
  const [wasting, setWasting] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)

  const stale = isStale(item.last_seen_date)
  const expired = expiring !== undefined && expiring.days_remaining < 0
  const expiringSoon = expiring !== undefined && expiring.days_remaining >= 0
  const busy = saving || removing || wasting
  const quantityText = formatQuantity(item)

  function startEditing(): void {
    setNameDraft(item.name)
    setQuantityDraft(item.quantity === null ? '' : String(item.quantity))
    setUnitDraft(item.unit ?? '')
    setCategoryDraft(item.category)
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

  async function handleConfirmWaste(): Promise<void> {
    setWasting(true)
    setActionError(null)
    try {
      await onWaste(item)
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : 'Could not log this item as wasted.')
    } finally {
      setWasting(false)
      setConfirmingWaste(false)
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
          <input
            type="checkbox"
            checked={selected}
            onChange={(event) => onSelectedChange(item, event.target.checked)}
            disabled={busy}
            className="mt-1.5 h-4 w-4 accent-ink-900"
            aria-label={`Select ${item.name}`}
          />
          <div className="flex flex-col gap-1">
            <div className="flex items-center gap-2">
              <span className="text-body-lg capitalize text-ink-900">{item.name}</span>
              {expired && <Stamp signal="negative">expired</Stamp>}
              {expiringSoon && <Stamp signal="active">expiring soon</Stamp>}
              {!expiring && stale && <Stamp signal="info">unsure if still have</Stamp>}
            </div>
            <p className="text-label text-steel-400">
              {item.category}
              {item.days_remaining !== null
                ? ` · ${item.days_remaining < 0 ? `${Math.abs(item.days_remaining)}d overdue` : `${item.days_remaining}d left`}`
                : ''}
            </p>
            {/* The backend's own real suggested_action copy, never rewritten here. */}
            {expiring && <p className="text-label text-ink-600">{expiring.suggested_action}</p>}
            {!expiring && stale && (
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

          {!confirmingWaste && !confirmingRemove && (
            <Button variant="ghost" onClick={startEditing} disabled={busy}>
              Edit
            </Button>
          )}

          {expired && !confirmingWaste && !confirmingRemove && (
            <Button
              variant="ghost"
              className="text-signal-negative hover:text-signal-negative"
              onClick={() => setConfirmingWaste(true)}
            >
              Throw out
            </Button>
          )}

          {confirmingWaste && (
            <div className="flex items-center gap-2">
              <span className="text-label text-ink-600">
                Log as wasted (expired) and remove it?
              </span>
              <Button
                variant="secondary"
                className="border-signal-negative text-signal-negative hover:bg-signal-negative/10"
                onClick={() => void handleConfirmWaste()}
                disabled={wasting}
              >
                {wasting ? 'Logging…' : 'Yes, throw out'}
              </Button>
              <Button variant="ghost" onClick={() => setConfirmingWaste(false)} disabled={wasting}>
                Cancel
              </Button>
            </div>
          )}

          {!confirmingWaste && !confirmingRemove ? (
            <Button
              variant="ghost"
              className="text-signal-negative hover:text-signal-negative"
              onClick={() => setConfirmingRemove(true)}
              disabled={busy}
            >
              Remove
            </Button>
          ) : confirmingRemove ? (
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
          ) : null}
        </div>
      </div>
    </Ticket>
  )
}
