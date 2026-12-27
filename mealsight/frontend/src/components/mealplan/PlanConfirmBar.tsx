import { Link } from 'react-router-dom'

import { Button } from '@/components/primitives/Button'
import { Stamp } from '@/components/primitives/Stamp'
import { Ticket } from '@/components/primitives/Ticket'
import { PLAN_SHARED_LINE } from '@/lib/browserProfile'
import { formatDay } from '@/lib/planDates'
import { describeReconcile } from '@/lib/planState'
import type { ReconcileSummary } from '@/types/pantry'

/** What an earlier confirmed plan contains, shown while a draft is being worked on beside it. */
export interface ActivePlanSummary {
  startDate: string
  endDate: string
  days: number
  recipes: string[]
}

interface PlanConfirmBarProps {
  /** confirmed: this plan is the active one. past: it is confirmed and its last day has gone by. */
  status: 'draft' | 'confirmed' | 'past'
  /** Items on the Grocery list for this plan, and how many are ticked (confirmed only). */
  listItems: number | null
  listTicked: number
  /** An earlier confirmed plan still active beside this draft. */
  otherActive: ActivePlanSummary | null
  onBackToActive: () => void
  busy: boolean
  confirming: boolean
  onConfirm: () => void
  /** Set while the user is being asked whether to replace what is on the Grocery list now. */
  replacePrompt: string | null
  /** The list being replaced has lines the user typed in; they stay on it, so the question says so. */
  keepsHandAdded?: boolean
  onReplace: () => void
  onKeep: () => void
  /** The Grocery list could not be updated, or another plan replaced it. */
  problem: { text: string; action: string; onAction: () => void } | null
  /** Confirmed plan only: the plan has changed since the Grocery list was last updated from it. */
  pending?: boolean
  onUpdateList?: () => void
  /** Confirmed plan only: the per-day controls are showing. The plan stays confirmed either way. */
  editing?: boolean
  onToggleEdit?: () => void
  /** What the last update of the Grocery list did to it (confirmed plans). */
  lastUpdate?: ReconcileSummary | null
}

/**
 * Where a plan stands: a draft (nothing shared yet), the confirmed plan whose shopping list is the Grocery page's
 * list, or a past one. Confirming asks before it replaces a list that is already there, and says what is in it.
 */
export function PlanConfirmBar({
  status,
  listItems,
  listTicked,
  otherActive,
  onBackToActive,
  busy,
  confirming,
  onConfirm,
  replacePrompt,
  keepsHandAdded = false,
  onReplace,
  onKeep,
  problem,
  pending = false,
  onUpdateList,
  editing = false,
  onToggleEdit,
  lastUpdate = null,
}: PlanConfirmBarProps) {
  return (
    <Ticket padding="compact">
      <div className="flex flex-wrap items-center gap-3" data-testid="plan-status">
        {status === 'draft' && <Stamp signal="info">draft</Stamp>}
        {status === 'confirmed' && <Stamp signal="positive">confirmed</Stamp>}
        {status === 'past' && <Stamp signal="info">past</Stamp>}

        {status === 'draft' && (
          <>
            <p className="text-body-lg text-ink-900">
              Confirm this plan to make its shopping list your Grocery list.
            </p>
            <Button variant="secondary" onClick={onConfirm} disabled={busy || confirming}>
              {confirming ? 'Confirming…' : 'Confirm this plan'}
            </Button>
          </>
        )}

        {status === 'confirmed' && onToggleEdit && (
          <Button
            variant={editing ? 'primary' : 'secondary'}
            onClick={onToggleEdit}
            disabled={busy}
          >
            {editing ? 'Done editing' : 'Edit plan'}
          </Button>
        )}

        {status !== 'draft' && (
          <p className="text-body-lg text-ink-900" data-testid="plan-list-line">
            {status === 'past'
              ? 'This plan is over. Its shopping list stays on the Grocery page until you confirm another plan. '
              : ''}
            {listItems === null
              ? 'Its shopping list is on the Grocery page.'
              : `Shopping list: ${listItems} item${listItems === 1 ? '' : 's'}, ${listTicked} ticked off, on the `}
            {listItems !== null && (
              <Link to="/grocery-list" className="underline hover:text-ink-600">
                Grocery page
              </Link>
            )}
            {listItems !== null && '.'}
          </p>
        )}
      </div>

      {status === 'confirmed' && pending && onUpdateList && (
        <div
          className="mt-3 flex flex-wrap items-center gap-3"
          role="status"
          data-testid="pending-changes"
        >
          <Stamp signal="info">changes pending</Stamp>
          <p className="text-body-lg text-ink-900">
            This plan has changed since the Grocery list was last updated from it.
          </p>
          <Button variant="secondary" onClick={onUpdateList} disabled={busy || confirming}>
            Update the Grocery list
          </Button>
        </div>
      )}

      {status === 'confirmed' && lastUpdate && !pending && (
        <p className="mt-3 text-body-lg text-ink-900" role="status" data-testid="reconcile-summary">
          {describeReconcile(lastUpdate)}
        </p>
      )}

      {otherActive && (
        <div className="mt-3 flex flex-wrap items-center gap-3" data-testid="other-active">
          <p className="text-label text-ink-600">
            Your confirmed plan ({formatDay(otherActive.startDate)} to{' '}
            {formatDay(otherActive.endDate)}, {otherActive.days} day
            {otherActive.days === 1 ? '' : 's'}) is still active. Confirming this draft replaces it.
          </p>
          <Button variant="ghost" onClick={onBackToActive} disabled={busy}>
            Back to the confirmed plan
          </Button>
        </div>
      )}

      {replacePrompt && (
        <div className="mt-3 flex flex-col gap-2" role="alertdialog" data-testid="replace-prompt">
          <p className="text-body-lg text-ink-900">
            Replace {replacePrompt}? This plan&apos;s list would take its place.
            {keepsHandAdded && ' The lines you added by hand would stay on it.'}
          </p>
          <div className="flex flex-wrap items-center gap-2">
            <Button variant="secondary" onClick={onReplace} disabled={confirming}>
              {confirming ? 'Replacing…' : 'Replace it'}
            </Button>
            <Button variant="ghost" onClick={onKeep} disabled={confirming}>
              Keep it
            </Button>
          </div>
        </div>
      )}

      {problem && (
        <div className="mt-3 flex flex-wrap items-center gap-3" data-testid="plan-problem">
          <p role="alert" className="text-label text-signal-negative">
            {problem.text}
          </p>
          <Button variant="ghost" onClick={problem.onAction} disabled={busy || confirming}>
            {problem.action}
          </Button>
        </div>
      )}

      {status !== 'past' && (
        <p className="mt-3 text-label text-steel-400" data-testid="plan-shared-line">
          {PLAN_SHARED_LINE}
        </p>
      )}
    </Ticket>
  )
}
