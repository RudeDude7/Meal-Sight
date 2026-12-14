import { Stamp } from '@/components/primitives/Stamp'
import type { Sufficiency } from '@/types/sufficiency'

interface SufficiencyNoteProps {
  /** Absent means nothing was checked (no pantry read, no matched lines): then nothing is claimed. */
  sufficiency: Sufficiency | null | undefined
}

const plural = (n: number): string => `${n} ${n === 1 ? 'line' : 'lines'}`

/**
 * Is there ENOUGH of what you already have? One component for every place a recipe is shown: the recommendation's
 * ingredient list, a what-if explorer card, a planned day. It never says a recipe cannot be cooked; it lists what
 * is measurably short ("Eggs: have 1 of 3", the backend's own words) and says how many lines could not be checked
 * and why, so an unchecked line is visible and never read as "enough". Only about a fifth of lines can be checked
 * on a pantry where no container amounts were entered, and this says so every time rather than implying more.
 */
export function SufficiencyNote({ sufficiency }: SufficiencyNoteProps) {
  if (!sufficiency) return null
  const total = sufficiency.checked_count + sufficiency.not_checked_count
  if (total === 0) return null

  return (
    <div className="mt-3 flex flex-col gap-2" data-testid="sufficiency">
      {sufficiency.short.length > 0 && (
        <div data-testid="sufficiency-short">
          <Stamp signal="info">may be short</Stamp>
          <ul className="mt-2 flex flex-col gap-1">
            {sufficiency.short.map((line) => (
              <li key={line.name} className="text-label text-signal-info">
                {line.note}
                {line.importance === 'critical' ? ' (a main ingredient)' : ''}
              </li>
            ))}
          </ul>
        </div>
      )}

      {sufficiency.not_checked_count > 0 ? (
        <details data-testid="sufficiency-not-checked">
          <summary className="cursor-pointer text-label text-steel-400">
            {`Quantities not checked for ${sufficiency.not_checked_count} of ${plural(total)} you have.`}
          </summary>
          <ul className="mt-1 flex flex-col gap-0.5">
            {sufficiency.not_checked.map((line) => (
              <li key={line.name} className="text-label text-steel-400">
                {`${line.name}: ${line.note ?? 'not checked'}`}
              </li>
            ))}
          </ul>
        </details>
      ) : (
        sufficiency.short.length === 0 && (
          <p className="text-label text-steel-400" data-testid="sufficiency-all-checked">
            {`Quantities checked for all ${plural(total)} you have: enough.`}
          </p>
        )
      )}
    </div>
  )
}
