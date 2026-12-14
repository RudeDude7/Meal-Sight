import { Button } from '@/components/primitives/Button'
import { Stamp } from '@/components/primitives/Stamp'
import { Ticket } from '@/components/primitives/Ticket'
import { formatDay } from '@/lib/planDates'
import type { AffectedDay } from '@/lib/planState'

interface AfterCookNoticeProps {
  /** The date of the day just cooked. */
  cookedDate: string
  affected: AffectedDay[]
  /** How long re-checking the later days took, in seconds. */
  seconds: number
  daysChecked: number
  busy: boolean
  /** Keep every recipe as planned and refresh what each needs to buy against the pantry as it is now. */
  onUpdateList: () => void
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
 * chooses whether to just refresh the shopping list, re-plan the affected days, or leave the plan alone. A locked
 * day is listed as affected but is never touched by a re-plan, since the lock was deliberate.
 */
export function AfterCookNotice({
  cookedDate,
  affected,
  seconds,
  daysChecked,
  busy,
  onUpdateList,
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
              : `Cooking ${formatDay(cookedDate)} changed ${affected.length} later ${affected.length === 1 ? 'day' : 'days'}.`}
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
          <Button variant="secondary" onClick={onUpdateList} disabled={busy}>
            Update the shopping list
          </Button>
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
