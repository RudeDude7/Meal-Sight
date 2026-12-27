import { useState, type FormEvent } from 'react'

import { ApiError } from '@/api/client'
import { Button } from '@/components/primitives/Button'
import { Ticket } from '@/components/primitives/Ticket'
import { usePersistedState } from '@/lib/usePersistedState'

interface AddGroceryItemFormProps {
  /** Adds the item; rejects with the reason (for example, it is already on the list). */
  onAdd: (name: string, quantity: number | null, unit: string | null) => Promise<void>
}

const FIELD =
  'rounded-sm border border-ink-900/10 bg-paper-raised px-3 py-2 text-body-lg text-ink-900'

/**
 * Adds an item by hand. Only the name is needed: the store section is worked out from it, and quantity and unit are
 * optional. It is a real form, so Enter submits it, and a refusal is said in words.
 */
export function AddGroceryItemForm({ onAdd }: AddGroceryItemFormProps) {
  // The three fields are kept (this tab) if the page is left half-filled in, as on the Pantry page's add form.
  const str = (v: unknown): string | null => (typeof v === 'string' ? v : null)
  const [name, setName] = usePersistedState('mealsight.grocery.add.name.v1', 'session', '', str)
  const [quantity, setQuantity] = usePersistedState(
    'mealsight.grocery.add.qty.v1',
    'session',
    '',
    str,
  )
  const [unit, setUnit] = usePersistedState('mealsight.grocery.add.unit.v1', 'session', '', str)
  const [adding, setAdding] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function handleSubmit(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault()
    if (name.trim() === '' || adding) return
    const amount = quantity.trim() === '' ? null : Number(quantity)
    if (amount !== null && (Number.isNaN(amount) || amount <= 0)) {
      setError('The quantity must be more than 0. Leave it blank if you don’t know it.')
      return
    }
    setAdding(true)
    setError(null)
    try {
      await onAdd(name.trim(), amount, unit.trim() || null)
      setName('')
      setQuantity('')
      setUnit('')
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not add that.')
    } finally {
      setAdding(false)
    }
  }

  return (
    <Ticket padding="compact">
      <form onSubmit={(event) => void handleSubmit(event)} className="flex flex-col gap-2">
        <div className="flex flex-wrap items-end gap-3">
          <label className="flex flex-col gap-1">
            <span className="text-label text-ink-600">Add an item</span>
            <input
              type="text"
              value={name}
              onChange={(event) => setName(event.target.value)}
              placeholder="e.g. milk"
              disabled={adding}
              className={`${FIELD} w-56`}
              aria-label="Item to add"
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
              placeholder="optional"
              disabled={adding}
              className={`${FIELD} w-28 font-mono`}
              aria-label="Quantity to add"
            />
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-label text-ink-600">Unit</span>
            <input
              type="text"
              value={unit}
              onChange={(event) => setUnit(event.target.value)}
              placeholder="optional"
              disabled={adding}
              className={`${FIELD} w-24`}
              aria-label="Unit to add"
            />
          </label>
          <Button type="submit" variant="secondary" disabled={adding || name.trim() === ''}>
            {adding ? 'Adding…' : 'Add'}
          </Button>
        </div>
        {error && (
          <p role="alert" className="text-label text-signal-negative">
            {error}
          </p>
        )}
      </form>
    </Ticket>
  )
}
