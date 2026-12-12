import { useCallback, useEffect, useState } from 'react'

import { forgetAlias, listAliases } from '@/api/pantry'
import { Button } from '@/components/primitives/Button'
import { Ticket } from '@/components/primitives/Ticket'
import type { PantryAlias } from '@/types/pantry'

/**
 * The corrections this browser's backend remembers for photo readings vision was unsure about: "when vision
 * writes X, say Y". They apply to the next photo only, never to recipes, and can be forgotten one at a time.
 * Renders nothing when there are none. `refreshKey` changes when the pantry reloads (a rename may have added one).
 */
export function RememberedCorrections({ refreshKey }: { refreshKey: unknown }) {
  const [aliases, setAliases] = useState<PantryAlias[]>([])
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    listAliases(controller.signal)
      .then((response) => setAliases(response.aliases))
      .catch(() => {
        /* a list that cannot load is simply not shown */
      })
    return () => controller.abort()
  }, [refreshKey])

  const forget = useCallback(async (alias: PantryAlias) => {
    try {
      await forgetAlias(alias.vision_key)
      setAliases((current) => current.filter((a) => a.vision_key !== alias.vision_key))
      setError(null)
    } catch {
      setError('Could not forget that correction. Try again.')
    }
  }, [])

  if (aliases.length === 0) return null

  return (
    <Ticket padding="compact" data-testid="remembered-corrections">
      <h2 className="text-label text-ink-900">Remembered corrections</h2>
      <p className="mt-1 text-label text-steel-400">
        When a photo’s reading matches the left side, the pantry uses the right side. This only
        affects photos, not recipes. Forget one to see what vision wrote again.
      </p>
      <ul className="mt-3 flex flex-col gap-2">
        {aliases.map((alias) => (
          <li key={alias.vision_key} className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-body text-ink-900">
              “{alias.vision_text}” → <span className="capitalize">{alias.name}</span>
            </span>
            <Button
              variant="ghost"
              onClick={() => void forget(alias)}
              aria-label={`Forget ${alias.name}`}
            >
              Forget
            </Button>
          </li>
        ))}
      </ul>
      {error && <p className="mt-2 text-label text-signal-negative">{error}</p>}
    </Ticket>
  )
}
