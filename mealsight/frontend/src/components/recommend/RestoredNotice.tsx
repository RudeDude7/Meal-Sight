import { Stamp } from '@/components/primitives/Stamp'
import { Ticket } from '@/components/primitives/Ticket'

interface RestoredNoticeProps {
  /** When the recommendation was made, already worded ("today at 14:02", "3 days ago"). */
  madeAt: string
  /** The pantry now differs from the pantry when it was made. null: not known. */
  pantryChanged: boolean | null
  /** The recipe is no longer in the recipe database. */
  recipeGone: boolean
}

/**
 * A recommendation brought back from this browser is never presented as if it had just been made: it says when,
 * and what has changed since that it can tell. It was worked out against the pantry as it was then.
 */
export function RestoredNotice({ madeAt, pantryChanged, recipeGone }: RestoredNoticeProps) {
  return (
    <div data-testid="restored-notice">
      <Ticket
        padding="compact"
        className={recipeGone ? 'border-signal-negative' : 'border-signal-info'}
      >
        <div className="flex flex-wrap items-center gap-3">
          {recipeGone ? (
            <Stamp signal="negative">recipe removed</Stamp>
          ) : (
            <Stamp signal="info">restored</Stamp>
          )}
          <p className="text-body-lg text-ink-900">
            {recipeGone
              ? `Made ${madeAt}. The recipe in it is no longer in the recipe database, so it cannot be cooked from here.`
              : `Made ${madeAt}, against your pantry as it was then.${
                  pantryChanged ? ' Your pantry has changed since, so check it still fits.' : ''
                }`}
          </p>
        </div>
      </Ticket>
    </div>
  )
}
