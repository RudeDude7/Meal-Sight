import { amountText } from '@/lib/plurals'
import { useState } from 'react'

import { ApiError } from '@/api/client'
import { AmountFields } from '@/components/pantry/AmountFields'
import { ExpiryEditor } from '@/components/pantry/ExpiryEditor'
import { Button } from '@/components/primitives/Button'
import { Well } from '@/components/primitives/Well'
import { PANTRY_CATEGORIES } from '@/lib/pantryCategories'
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
 * Add what was BOUGHT to the pantry, with the pantry's own fields: name, quantity, unit, category, expiry and the
 * size of one container. They start from the line (a starting point) and the user replaces any or all of them:
 * buying a 500 g bag against a 3.75 g line is the normal case, so it is never warned about. The list line keeps
 * saying what the recipe needs and is not rewritten by what was bought. If the pantry already holds the item the
 * form says how much, and what it will do: add this to it (the default) or replace it. Units are never converted:
 * a mismatch with what the pantry counts it in is said here and refused by the pantry.
 */
export function StockInPantryForm({ item, pantry, onSubmit, onCancel }: StockInPantryFormProps) {
  const plan = stockPlanFor(item, pantry)
  const [draft, setDraft] = useState<StockDraft>(plan.draft)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const mismatch = unitMismatch(item, draft, pantry)
  const renamed = draft.name.trim().toLowerCase() !== item.name.toLowerCase()
  const label = item.name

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
        <p className="text-label text-ink-600" data-testid="stock-line">
          The list line stays as it is: {item.quantity_text ?? item.name} is what the recipe needs.
          Enter what you bought.
        </p>
        {pantry && !renamed ? (
          <p className="text-label text-ink-600" data-testid="stock-existing">
            Your pantry has{' '}
            {pantry.quantity !== null
              ? (pantry.quantity_text ?? amountText(pantry.quantity, pantry.unit))
              : 'some (quantity unknown)'}{' '}
            of {item.name}.
          </p>
        ) : renamed ? (
          <p className="text-label text-ink-600">
            The pantry works out what it already holds under that name when it adds it.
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
            <span className="text-label text-ink-600">Item bought</span>
            <input
              type="text"
              value={draft.name}
              onChange={(event) => setDraft({ ...draft, name: event.target.value })}
              disabled={saving}
              className={`${FIELD} w-56`}
              aria-label={`Name bought for ${label}`}
            />
          </label>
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
          <label className="flex flex-col gap-1">
            <span className="text-label text-ink-600">Category</span>
            <select
              value={draft.category}
              onChange={(event) => setDraft({ ...draft, category: event.target.value })}
              disabled={saving}
              className={FIELD}
              aria-label={`Category bought for ${label}`}
            >
              <option value="auto">work it out from the name</option>
              {PANTRY_CATEGORIES.map((cat) => (
                <option key={cat} value={cat}>
                  {cat}
                </option>
              ))}
            </select>
          </label>
          <AmountFields
            draft={draft.amount}
            onChange={(amount) => setDraft({ ...draft, amount })}
            disabled={saving}
            label={`${item.name} bought`}
            heading="Amount in each (optional)"
          />
          {pantry && !renamed && (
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
        <ExpiryEditor
          draft={draft.expiry}
          onChange={(expiry) => setDraft({ ...draft, expiry })}
          disabled={saving}
          label={`${label} bought`}
        />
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
