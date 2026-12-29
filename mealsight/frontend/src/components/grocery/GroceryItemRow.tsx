import { useState } from 'react'

import { ApiError } from '@/api/client'
import type { GroceryItemChanges } from '@/api/grocery'
import { DislikeMark } from '@/components/common/DislikeMark'
import { StockInPantryForm } from '@/components/grocery/StockInPantryForm'
import { Button } from '@/components/primitives/Button'
import { Stamp } from '@/components/primitives/Stamp'
import { Well } from '@/components/primitives/Well'
import type { StockDraft } from '@/lib/groceryStock'
import { groceryAmountText } from '@/lib/groceryText'
import { formatDay } from '@/lib/planDates'
import type { GroceryListItem, PantryItem } from '@/types/pantry'

interface GroceryItemRowProps {
  item: GroceryListItem
  checked: boolean
  onToggle: () => void
  /** Present for a line in the basket: un-ticks it and returns it to its section (it stays on the list). */
  onPutBack?: () => void
  /** Present on the Grocery page: saves a rename or a new quantity or unit. Absent where the list is read-only. */
  onEdit?: (item: GroceryListItem, changes: GroceryItemChanges) => Promise<void>
  /** Present on the Grocery page: removes the item (the page offers an undo). */
  onRemove?: (item: GroceryListItem) => void
  /** Present for a ticked line on the Grocery page: adds what was bought to the pantry. */
  onStock?: (item: GroceryListItem, draft: StockDraft) => Promise<void>
  /** What the pantry holds under this name now, shown in the add-to-pantry form. */
  pantryItem?: PantryItem
  /** The user has marked this ingredient as a dislike: the line stays, and says so. */
  disliked?: boolean
}

const FIELD =
  'rounded-sm border border-ink-900/10 bg-paper-raised px-3 py-2 text-body-lg text-ink-900'

/**
 * One list line. On the Grocery page it also edits in place, the way a pantry row does: Edit turns the row into a
 * small form (name, quantity, unit) with Save and Cancel, and saves only what changed. Remove is one click, with no
 * "are you sure": the page puts an Undo up instead, which is the kinder way to be able to take it back.
 */
export function GroceryItemRow({
  item,
  checked,
  onToggle,
  onPutBack,
  onEdit,
  onRemove,
  onStock,
  pantryItem,
  disliked = false,
}: GroceryItemRowProps) {
  const amount = groceryAmountText(item)
  const had = item.quantities[0]
  const [editing, setEditing] = useState(false)
  const [stocking, setStocking] = useState(false)
  const [nameDraft, setNameDraft] = useState(item.name)
  const [quantityDraft, setQuantityDraft] = useState('')
  const [unitDraft, setUnitDraft] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  function startEditing(): void {
    setNameDraft(item.name)
    setQuantityDraft(had?.quantity != null ? String(had.quantity) : '')
    setUnitDraft(had?.unit ?? '')
    setError(null)
    setEditing(true)
  }

  async function handleSave(): Promise<void> {
    if (!onEdit) return
    const changes: GroceryItemChanges = {}
    if (nameDraft.trim() === '') {
      setError('Give the item a name.')
      return
    }
    if (nameDraft.trim().toLowerCase() !== item.name) changes.name = nameDraft.trim()
    const quantity = quantityDraft.trim() === '' ? null : Number(quantityDraft)
    if (quantity !== null && (Number.isNaN(quantity) || quantity <= 0)) {
      setError('The quantity must be more than 0. Leave it blank if you don’t know it.')
      return
    }
    if (quantity !== (had?.quantity ?? null)) changes.quantity = quantity
    if ((unitDraft.trim() || null) !== (had?.unit ?? null)) changes.unit = unitDraft.trim() || null
    if (Object.keys(changes).length === 0) {
      setEditing(false)
      return
    }
    setSaving(true)
    setError(null)
    try {
      await onEdit(item, changes)
      setEditing(false)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not save this change.')
    } finally {
      setSaving(false)
    }
  }

  if (editing) {
    return (
      <li className="py-2">
        <Well className="flex flex-col gap-3 p-4">
          <div className="flex flex-wrap items-end gap-3">
            <label className="flex flex-col gap-1">
              <span className="text-label text-ink-600">Item</span>
              <input
                type="text"
                value={nameDraft}
                onChange={(event) => setNameDraft(event.target.value)}
                disabled={saving}
                className={`${FIELD} w-56`}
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
                placeholder="none"
                disabled={saving}
                className={`${FIELD} w-24 font-mono`}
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
                className={`${FIELD} w-24`}
                aria-label={`Unit for ${item.name}`}
              />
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
          {error && <p className="text-label text-signal-negative">{error}</p>}
        </Well>
      </li>
    )
  }

  return (
    <li className="flex items-start gap-3 py-2">
      <input
        type="checkbox"
        checked={checked}
        onChange={onToggle}
        className="mt-1 h-4 w-4 shrink-0 accent-signal-active"
        aria-label={`Checked off: ${item.name}`}
      />
      <div className="flex-1">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <span
            className={[
              'text-body-lg',
              checked ? 'text-steel-400 line-through' : 'text-ink-900',
            ].join(' ')}
          >
            {/* A line with no amount of its own shows the server's whole line, as it always did. */}
            {(amount === null && item.quantity_text ? item.quantity_text : item.name)
              .charAt(0)
              .toUpperCase() +
              (amount === null && item.quantity_text ? item.quantity_text : item.name).slice(1)}
            {disliked && <DislikeMark />}
          </span>
          {amount && (
            <span className="text-body-lg text-ink-600" data-testid="line-amount">
              {amount}
            </span>
          )}
          <span className="text-label text-steel-400">
            {item.manual
              ? 'added by you'
              : item.for_kept
                ? 'for your kept recipe'
                : item.importance}
          </span>
        </div>
        {item.needed_on && item.needed_on.length > 0 ? (
          <p className="text-label text-steel-400" data-testid="needed-on">
            {item.needed_on.map(formatDay).join(' · ')}
            {item.needed_for.length > 0 ? ` — for ${item.needed_for.join(', ')}` : ''}
          </p>
        ) : (
          item.needed_for.length > 0 && (
            <p className="text-label text-steel-400">for {item.needed_for.join(', ')}</p>
          )
        )}
        {/* The backend's own real verify_note copy — never rewritten here. */}
        {item.is_staple && item.verify_note && (
          <p className="text-label text-signal-info">{item.verify_note}</p>
        )}
        {item.covered_note && <p className="text-label text-signal-info">{item.covered_note}</p>}
        {item.dropped_from_plan && (
          <p className="text-label text-signal-info" data-testid="dropped-from-plan">
            You bought this, but it is no longer in the plan.
          </p>
        )}
        {item.quantity_increased && (
          <p className="text-label text-signal-info" data-testid="quantity-increased">
            Quantity increased since you bought this: check you have enough.
          </p>
        )}
        {item.remainder && (
          <p className="text-label text-signal-info" data-testid="remainder">
            You bought some of this. What is left to buy is the rest.
          </p>
        )}
        {item.new_since_confirm && (
          <div className="mt-1" data-testid="new-since-confirm">
            <Stamp signal="info">new since you confirmed</Stamp>
          </div>
        )}
        {checked && item.stocked && (
          <div className="mt-1">
            <Stamp signal="positive">in your pantry</Stamp>
          </div>
        )}
        {stocking && onStock && (
          <StockInPantryForm
            item={item}
            pantry={pantryItem}
            onCancel={() => setStocking(false)}
            onSubmit={async (draft) => {
              await onStock(item, draft)
              setStocking(false)
            }}
          />
        )}
      </div>
      {(onEdit || onRemove || onPutBack || (onStock && checked && !item.stocked)) && (
        <div className="flex shrink-0 items-center">
          {onStock && checked && !item.stocked && (
            <Button
              variant="secondary"
              onClick={() => setStocking((open) => !open)}
              aria-expanded={stocking}
              aria-label={`Add ${item.name} to the pantry`}
            >
              Add to pantry
            </Button>
          )}
          {onPutBack && (
            <Button variant="ghost" onClick={onPutBack} aria-label={`Put back ${item.name}`}>
              Put back
            </Button>
          )}
          {onEdit && (
            <Button variant="ghost" onClick={startEditing} aria-label={`Edit ${item.name}`}>
              Edit
            </Button>
          )}
          {onRemove && (
            <Button
              variant="ghost"
              className="text-signal-negative hover:text-signal-negative"
              onClick={() => onRemove(item)}
              aria-label={`Remove ${item.name}`}
            >
              Remove
            </Button>
          )}
        </div>
      )}
    </li>
  )
}
