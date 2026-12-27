import { Button } from '@/components/primitives/Button'
import { Stamp } from '@/components/primitives/Stamp'
import { Ticket } from '@/components/primitives/Ticket'
import { formatDay } from '@/lib/planDates'
import type { AffectedDay } from '@/lib/planState'

/**
 * Which list the page is talking about, and where it stands. A draft plan has only its own shopping list, which is
 * re-derived at once. A confirmed plan's list lives on the Grocery page and is theirs: it is updated only when the
 * user presses the button, so right after a cook it is "pending" and the confirm bar below says so (once).
 */
export type AfterCookList = 'draft' | 'pending' | 'synced'

interface AfterCookNoticeProps {
  list: AfterCookList
  /** The date of the day just cooked. */
  cookedDate: string
  affected: AffectedDay[]
  /** How long re-checking the later days took, in seconds. */
  seconds: number
  daysChecked: number
  busy: boolean
  /** Re-choose the affected days the user has not locked. */
  onReplan: () => void
  onDismiss: () => void
}

const what = (day: AffectedDay): string => {
  const parts: string[] = []
  if (day.newlyMissing.length > 0) parts.push(`now needs ${day.newlyMissing.join(', ')}`)
  if (day.nowUncookable) parts.push('can no longer be cooked from your pantry')
  return parts.join(' and ')
}

/**
 * Shown right after a planned day is cooked. Cooking uses ingredients later days were counting on; the plan checks
 * the later days against the pantry as it now is and says which ones changed. It never rearranges itself: the user
 * chooses whether to re-plan the affected days or leave them. It says the list is up to date only where that is true
 * (see AfterCookList): never over a "changes pending" banner. A locked day is listed as affected but is never touched
 * by a re-plan, since the lock was deliberate.
 */
export function AfterCookNotice({
  list,
  cookedDate,
  affected,
  seconds,
  daysChecked,
  busy,
  onReplan,
  onDismiss,
}: AfterCookNoticeProps) {
  const replannable = affected.filter((day) => !day.locked)
  return (
    <Ticket padding="compact">
      <div className="flex flex-col gap-3" data-testid="after-cook">
        <div className="flex flex-wrap items-center gap-3">
          <Stamp signal={affected.length > 0 ? 'info' : 'positive'}>
            {affected.length > 0 ? 'later days affected' : 'no later day affected'}
          </Stamp>
          <p className="text-body-lg text-ink-900">
            {affected.length === 0
              ? `Cooking ${formatDay(cookedDate)} doesn't change any day after it.`
              : `Cooking ${formatDay(cookedDate)} changed ${affected.length} later ${affected.length === 1 ? 'day' : 'days'}.`}{' '}
            {list === 'draft' && "This plan's shopping list is up to date."}
            {list === 'synced' && 'The Grocery list is up to date.'}
          </p>
          <span className="text-label text-steel-400" data-testid="after-cook-timing">
            Checked {daysChecked} {daysChecked === 1 ? 'day' : 'days'} against your pantry in{' '}
            {seconds.toFixed(1)}s.
          </span>
        </div>

        {affected.length > 0 && (
          <ul className="flex flex-col gap-1">
            {affected.map((day) => (
              <li key={day.index} className="text-body-lg text-ink-900" data-testid="affected-row">
                <strong>{formatDay(day.date)}</strong>, {day.recipeName}: {what(day)}.
                {day.locked && (
                  <span className="text-label text-signal-info">
                    {' '}
                    Locked, so a re-plan will leave it as it is.
                  </span>
                )}
              </li>
            ))}
          </ul>
        )}

        <div className="flex flex-wrap items-center gap-2">
          {replannable.length > 0 && (
            <Button variant="secondary" onClick={onReplan} disabled={busy}>
              {replannable.length === 1
                ? 'Re-plan the affected day'
                : `Re-plan the ${replannable.length} affected days`}
            </Button>
          )}
          <Button variant="ghost" onClick={onDismiss} disabled={busy}>
            Leave the plan as it is
          </Button>
        </div>
      </div>
    </Ticket>
  )
}
