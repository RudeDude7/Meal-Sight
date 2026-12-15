import { useState, type FormEvent } from 'react'

import { usePersistedState } from '@/lib/usePersistedState'

import { ApiError } from '@/api/client'
import { AmountFields } from '@/components/pantry/AmountFields'
import { ExpiryEditor } from '@/components/pantry/ExpiryEditor'
import { Button } from '@/components/primitives/Button'
import { Well } from '@/components/primitives/Well'
import { expiryChangesFrom, expiryDraftFrom } from '@/lib/expiryDraft'
import { amountError, amountFields, blankAmount } from '@/lib/packageAmount'
import { PANTRY_CATEGORIES } from '@/lib/pantryCategories'
import type { ConfirmItemInput } from '@/types/pantry'

interface AddPantryItemFormProps {
  /** Rejects with an Error whose message is shown to the user when the item is refused. */
  onAdd: (item: ConfirmItemInput) => Promise<void>
}

/** "auto" asks the backend to work the category out from the name, the way a photo's items are. */
const AUTO = 'auto'

const FIELD =
  'rounded-sm border border-ink-900/10 bg-paper-raised px-3 py-2 text-body-lg text-ink-900'

/**
 * Adds one item by hand. Category defaults to "work it out from the name" (the backend derives the shelf life from
 * it, so a wrong default would quietly give an item the wrong life). Expiry uses the same editor as editing a saved
 * item and reviewing a captured one. It is a real form, so Enter in a field submits it, and a refused item shows why
 * instead of failing silently.
 */
export function AddPantryItemForm({ onAdd }: AddPantryItemFormProps) {
  // The four plain fields are kept (this tab) if the page is left half-filled in.
  const str = (v: unknown): string | null => (typeof v === 'string' ? v : null)
  const [name, setName] = usePersistedState('mealsight.pantry.add.name.v1', 'session', '', str)
  const [quantity, setQuantity] = usePersistedState(
    'mealsight.pantry.add.qty.v1',
    'session',
    '',
    str,
  )
  const [unit, setUnit] = usePersistedState('mealsight.pantry.add.unit.v1', 'session', '', str)
  const [category, setCategory] = usePersistedState<string>(
    'mealsight.pantry.add.cat.v1',
    'session',
    AUTO,
    str,
  )
  const [expiry, setExpiry] = useState(() => expiryDraftFrom(null))
  const [amount, setAmount] = useState(blankAmount)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const canSubmit = name.trim().length > 0 && !submitting

  async function handleSubmit(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault()
    if (!canSubmit) return
    const parsedQuantity = quantity.trim() === '' ? null : Number(quantity)
    if (parsedQuantity !== null && (Number.isNaN(parsedQuantity) || parsedQuantity <= 0)) {
      setError('Quantity must be more than 0. Leave it blank if you don’t know it.')
      return
    }
    const amountProblem = amountError(amount)
    if (amountProblem !== null) {
      setError(amountProblem)
      return
    }
    const expiryResult = expiryChangesFrom(expiry, null)
    if (expiryResult.error !== null) {
      setError(expiryResult.error)
      return
    }
    setSubmitting(true)
    setError(null)
    try {
      await onAdd({
        name: name.trim(),
        quantity: parsedQuantity,
        unit: unit.trim() || null,
        category,
        mode: 'add',
        ...amountFields(amount),
        ...expiryResult.changes,
      })
      setName('')
      setQuantity('')
      setUnit('')
      setCategory(AUTO)
      setExpiry(expiryDraftFrom(null))
      setAmount(blankAmount())
    } catch (caught) {
      setError(
        caught instanceof ApiError || caught instanceof Error
          ? caught.message
          : 'That item could not be added. Try again.',
      )
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <Well className="p-4">
      <form
        onSubmit={(event) => void handleSubmit(event)}
        className="flex flex-col gap-3"
        aria-label="Add an item"
      >
        <div className="flex flex-wrap items-end gap-3">
          <label className="flex flex-col gap-1">
            <span className="text-label text-ink-600">Item</span>
            <input
              type="text"
              value={name}
              onChange={(event) => setName(event.target.value)}
              placeholder="e.g. flour"
              className={`w-40 ${FIELD}`}
            />
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-label text-ink-600">Quantity</span>
            <input
              type="number"
              min={0}
              step="any"
              value={quantity}
              onChange={(event) => setQuantity(event.target.value)}
              className={`w-16 ${FIELD}`}
            />
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-label text-ink-600">Unit</span>
            <input
              type="text"
              value={unit}
              onChange={(event) => setUnit(event.target.value)}
              placeholder="optional"
              className={`w-24 ${FIELD}`}
            />
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-label text-ink-600">Category</span>
            <select
              value={category}
              onChange={(event) => setCategory(event.target.value)}
              className={FIELD}
              aria-label="Category for new item"
            >
              <option value={AUTO}>Work it out from the name</option>
              {PANTRY_CATEGORIES.map((cat) => (
                <option key={cat} value={cat}>
                  {cat}
                </option>
              ))}
            </select>
          </label>
        </div>
        <div className="flex flex-wrap items-end gap-3">
          <AmountFields
            draft={amount}
            onChange={setAmount}
            disabled={submitting}
            label="new item"
          />
          <p className="max-w-sm text-label text-steel-400">
            From the label, for one jar or pack. With it, cooking uses up the amount and the pantry
            shows how full it is.
          </p>
        </div>
        <ExpiryEditor draft={expiry} onChange={setExpiry} disabled={submitting} label="new item" />
        <div className="flex flex-wrap items-center gap-3">
          <Button type="submit" variant="primary" disabled={!canSubmit}>
            {submitting ? 'Adding…' : 'Add item'}
          </Button>
          {error !== null && (
            <p role="alert" className="text-label text-signal-negative">
              {error}
            </p>
          )}
        </div>
      </form>
    </Well>
  )
}
