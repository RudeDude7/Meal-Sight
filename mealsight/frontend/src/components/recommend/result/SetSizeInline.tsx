import { useState } from 'react'

import { editPantryItem } from '@/api/pantry'
import { ApiError } from '@/api/client'
import { AmountFields } from '@/components/pantry/AmountFields'
import { Button } from '@/components/primitives/Button'
import { amountError, amountFields, type AmountDraft } from '@/lib/packageAmount'
import type { SkippedIngredient } from '@/types/cook'

/**
 * The size of one container, asked for where the cook found it missing: a line in the receipt that could not come
 * off the pantry because the row ("1 bag") has no amount. Inline and optional, never a dialog; saving it sets the row's
 * amount (full containers) and the next cook takes the recipe's amount off it.
 */
export function SetSizeInline({ item }: { item: SkippedIngredient }) {
  const [draft, setDraft] = useState<AmountDraft>({ size: '', unit: item.size_unit ?? 'g' })
  const [status, setStatus] = useState<'idle' | 'saving' | 'saved'>('idle')
  const [notes, setNotes] = useState<string[]>([])
  const [error, setError] = useState<string | null>(null)
  const container = item.pantry_unit ?? 'container'
  const label = item.pantry_name ?? item.name

  async function save(): Promise<void> {
    const problem = amountError(draft)
    if (draft.size.trim() === '' || problem !== null) {
      setError(problem ?? `Enter how much is in each ${container}.`)
      return
    }
    setError(null)
    setStatus('saving')
    try {
      const result = await editPantryItem(item.pantry_item_id as number, amountFields(draft))
      setNotes(result.notes ?? [])
      setStatus('saved')
    } catch (err) {
      setStatus('idle')
      setError(
        err instanceof ApiError && err.status === 404
          ? 'That item is no longer in your pantry.'
          : err instanceof ApiError
            ? err.message
            : 'Could not save that size.',
      )
    }
  }

  if (status === 'saved') {
    return (
      <p className="mt-1 text-label text-signal-positive" data-testid="size-saved">
        Saved: each {container} of {label} holds {draft.size} {draft.unit}. It will be taken off
        from your next cook.{notes.length > 0 ? ` ${notes.join(' ')}` : ''}
      </p>
    )
  }
  return (
    <div className="mt-1 flex flex-wrap items-end gap-2" data-testid="set-size">
      <AmountFields
        draft={draft}
        onChange={setDraft}
        disabled={status === 'saving'}
        label={label}
        heading={`Amount in each ${container}`}
        kinds={item.size_units}
      />
      <Button variant="secondary" onClick={() => void save()} disabled={status === 'saving'}>
        Save size
      </Button>
      {error && <p className="w-full text-label text-signal-negative">{error}</p>}
    </div>
  )
}
