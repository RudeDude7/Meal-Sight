import { useEffect, useState } from 'react'

import { getPantry } from '@/api/pantry'
import { pantryNowLines } from '@/lib/pantryNow'
import type { DeductedIngredient } from '@/types/cook'

/**
 * What the pantry holds NOW for the lines a cook took from, read from the pantry as it is, not from the cook's receipt.
 * Shown when a cook only repeats an earlier one: nothing was taken off the second time, so the old change must not be
 * shown as if it were present.
 */
export function PantryNow({ deducted }: { deducted: DeductedIngredient[] }) {
  const [lines, setLines] = useState<string[] | null>(null)
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    let live = true
    getPantry()
      .then((pantry) => live && setLines(pantryNowLines(deducted, pantry.items)))
      .catch(() => live && setFailed(true))
    return () => {
      live = false
    }
  }, [deducted])
  if (failed)
    return (
      <p className="text-label text-signal-info">
        Your pantry could not be read just now, so it is not shown here.
      </p>
    )
  if (!lines) return <p className="text-label text-steel-400">Checking your pantry…</p>
  if (lines.length === 0) return null
  return (
    <div data-testid="pantry-now">
      <p className="text-label font-medium text-ink-600">In your pantry now</p>
      <ul className="mt-1 flex flex-col gap-1">
        {lines.map((line) => (
          <li key={line} className="text-body-lg text-ink-900">
            {line}
          </li>
        ))}
      </ul>
    </div>
  )
}
