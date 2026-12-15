import { useState } from 'react'

import { Button } from '@/components/primitives/Button'
import { Ticket } from '@/components/primitives/Ticket'
import type { GrocerySuggestion } from '@/types/pantry'

interface GrocerySuggestionsProps {
  suggestions: GrocerySuggestion[]
  /** Puts the item on the list. */
  onAdd: (name: string) => void
  /** "Not now": the item is not offered again while it still qualifies. */
  onDismiss: (names: string[]) => void
  busy: boolean
}

/** How many are shown before "Show all": a few suggestions are help, a screenful is noise. */
const SHOWN = 4

/**
 * Pantry items you will probably need to buy again: a container nearly empty, or something expired or about to be.
 * One line per item however many reasons it has. Each can go on the list or be turned down; turning one down is
 * remembered until the item stops qualifying, so it does not come back every visit.
 */
export function GrocerySuggestions({
  suggestions,
  onAdd,
  onDismiss,
  busy,
}: GrocerySuggestionsProps) {
  const [all, setAll] = useState(false)
  if (suggestions.length === 0) return null
  const shown = all ? suggestions : suggestions.slice(0, SHOWN)
  return (
    <div data-testid="grocery-suggestions">
      <Ticket padding="compact">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 className="text-heading text-ink-900">From your pantry ({suggestions.length})</h2>
          <Button
            variant="ghost"
            onClick={() => onDismiss(suggestions.map((s) => s.name))}
            disabled={busy}
          >
            Not now, any of them
          </Button>
        </div>
        <ul className="mt-2 flex flex-col divide-y divide-ink-900/10">
          {shown.map((s) => (
            <li key={s.name} className="flex flex-wrap items-center justify-between gap-2 py-2">
              <div>
                <p className="text-body-lg capitalize text-ink-900">{s.name}</p>
                <p className="text-label text-steel-400">
                  {s.reasons.map((r) => r.text).join(' · ')}
                </p>
              </div>
              <div className="flex items-center gap-1">
                <Button variant="secondary" onClick={() => onAdd(s.name)} disabled={busy}>
                  Add to list
                </Button>
                <Button
                  variant="ghost"
                  onClick={() => onDismiss([s.name])}
                  disabled={busy}
                  aria-label={`Not now: ${s.name}`}
                >
                  Not now
                </Button>
              </div>
            </li>
          ))}
        </ul>
        {suggestions.length > SHOWN && (
          <Button variant="ghost" onClick={() => setAll((v) => !v)}>
            {all ? 'Show fewer' : `Show all ${suggestions.length}`}
          </Button>
        )}
      </Ticket>
    </div>
  )
}
