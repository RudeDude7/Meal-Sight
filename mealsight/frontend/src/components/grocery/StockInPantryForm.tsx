import { useState } from 'react'

import { ApiError } from '@/api/client'
import { AmountFields } from '@/components/pantry/AmountFields'
import { Button } from '@/components/primitives/Button'
import { Well } from '@/components/primitives/Well'
import { stockDraftError, stockPlanFor, unitMismatch, type StockDraft } from '@/lib/groceryStock'
import type { GroceryListItem, PantryItem } from '@/types/pantry'

interface StockInPantryFormProps {
  item: GroceryListItem
  /** What the pantry holds under this name now, if anything. */
  pantry: PantryItem | undefined
  /** Writes it through the pantry's add path; rejects with the pantry's own reason (a unit that does not match). */
  onSubmit: (draft: StockDraft) => Promise<void>
  onCancel: () => void
}

const FIELD =
  'rounded-sm border border-ink-900/10 bg-paper-raised px-3 py-2 text-body-lg text-ink-900'

/**
 * Add what was bought to the pantry. Filled in from the line, and every field can be corrected before anything is
 * written. If the pantry already holds the item the form says how much, and what it will do: add this to it
 * (the default) or replace it. Units are never converted: a mismatch is said here and refused by the pantry.
 */
export function StockInPantryForm({ item, pantry, onSubmit, onCancel }: StockInPantryFormProps) {
  const plan = stockPlanFor(item, pantry)
  const [draft, setDraft] = useState<StockDraft>(plan.draft)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const mismatch = unitMismatch(item, draft, pantry)

  async function handleSubmit(): Promise<void> {
    const problem = stockDraftError(draft)
    if (problem) {
      setError(problem)
      return
    }
    setSaving(true)
    setError(null)
    try {
      await onSubmit(draft)
    } catch (err) {
      setError(
        err instanceof ApiError || err instanceof Error
          ? err.message
          : 'Could not add that to the pantry.',
      )
    } finally {
      setSaving(false)
    }
  }

  return (
    <Well className="mt-2 flex flex-col gap-3 p-4">
      <div data-testid="stock-form" className="flex flex-col gap-3">
        {pantry ? (
          <p className="text-label text-ink-600" data-testid="stock-existing">
            Your pantry has{' '}
            {pantry.quantity !== null
              ? `${pantry.quantity}${pantry.unit ? ` ${pantry.unit}` : ''}`
              : 'some (quantity unknown)'}{' '}
            of {item.name}.
          </p>
        ) : (
          <p className="text-label text-ink-600">Your pantry has none of this yet.</p>
        )}
        {plan.note && (
          <p className="text-label text-signal-info" data-testid="stock-note">
            {plan.note}
          </p>
        )}
        <div className="flex flex-wrap items-end gap-3">
          <label className="flex flex-col gap-1">
            <span className="text-label text-ink-600">Bought</span>
            <input
              type="number"
              min={0}
              step="any"
              value={draft.quantity}
              onChange={(event) => setDraft({ ...draft, quantity: event.target.value })}
              placeholder="unknown"
              disabled={saving}
              className={`${FIELD} w-28 font-mono`}
              aria-label={`Quantity bought of ${item.name}`}
            />
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-label text-ink-600">Unit</span>
            <input
              type="text"
              value={draft.unit}
              onChange={(event) => setDraft({ ...draft, unit: event.target.value })}
              placeholder="optional"
              disabled={saving}
              className={`${FIELD} w-24`}
              aria-label={`Unit bought of ${item.name}`}
            />
          </label>
          <AmountFields
            draft={draft.amount}
            onChange={(amount) => setDraft({ ...draft, amount })}
            disabled={saving}
            label={`${item.name} bought`}
            heading="Amount in each (optional)"
          />
          {pantry && (
            <label className="flex flex-col gap-1">
              <span className="text-label text-ink-600">If the pantry has it</span>
              <select
                value={draft.mode}
                onChange={(event) =>
                  setDraft({ ...draft, mode: event.target.value === 'replace' ? 'replace' : 'add' })
                }
                disabled={saving}
                className={FIELD}
                aria-label={`What to do with the pantry's ${item.name}`}
              >
                <option value="add">Add this to it</option>
                <option value="replace">Replace it with this</option>
              </select>
            </label>
          )}
        </div>
        {mismatch && (
          <p className="text-label text-signal-negative" data-testid="stock-mismatch">
            {mismatch}
          </p>
        )}
        {error && (
          <p role="alert" className="text-label text-signal-negative">
            {error}
          </p>
        )}
        <div className="flex items-center gap-2">
          <Button variant="secondary" onClick={() => void handleSubmit()} disabled={saving}>
            {saving ? 'Adding…' : 'Add to pantry'}
          </Button>
          <Button variant="ghost" onClick={onCancel} disabled={saving}>
            Cancel
          </Button>
        </div>
      </div>
    </Well>
  )
}
