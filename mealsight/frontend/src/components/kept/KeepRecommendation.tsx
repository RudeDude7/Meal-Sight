import { useState } from 'react'

import { ApiError } from '@/api/client'
import { getGroceryList } from '@/api/grocery'
import { keepRecommendation } from '@/api/kept'
import { Button } from '@/components/primitives/Button'
import { Ticket } from '@/components/primitives/Ticket'
import { formatDay } from '@/lib/planDates'
import { keepRequestFor } from '@/lib/kept'
import type { KeptStatus } from '@/types/kept'
import type { RecommendationResult } from '@/types/recommendation'

interface KeepRecommendationProps {
  result: RecommendationResult
  sessionId: string
  /** What is being worked toward now (to say what keeping this would replace). */
  current: KeptStatus | null
  /** It was kept: the page should look again. */
  onKept: () => void
}

/**
 * "Keep this recommendation": its missing items go on the grocery list and it becomes the one being worked toward.
 * It never does that silently when something else already has a claim. A confirmed meal plan owns the list, and keeping
 * adds the items to the plan's list without changing the plan; another kept recommendation is replaced only if the
 * user says so, and what that does to the list is said first.
 */
export function KeepRecommendation({
  result,
  sessionId,
  current,
  onKept,
}: KeepRecommendationProps) {
  const request = keepRequestFor(result, sessionId)
  const [phase, setPhase] = useState<'idle' | 'checking' | 'asking' | 'keeping'>('idle')
  const [plan, setPlan] = useState<{ start: string; end: string } | null>(null)
  const [error, setError] = useState<string | null>(null)
  const other = current?.kept && current.kept.session_id !== sessionId ? current : null

  if (!request) return null
  const itemCount = request.sections.reduce((n, s) => n + s.items.length, 0)

  async function doKeep(replace: boolean): Promise<void> {
    if (!request) return
    setPhase('keeping')
    setError(null)
    try {
      await keepRecommendation({ ...request, replace })
      onKept()
      setPhase('idle')
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not keep that.')
      setPhase('idle')
    }
  }

  async function start(): Promise<void> {
    setPhase('checking')
    setError(null)
    let found: { start: string; end: string } | null = null
    try {
      const list = await getGroceryList()
      if (list.plan) found = { start: list.plan.start_date, end: list.plan.end_date }
    } catch {
      // no list yet (404) or unreachable: nothing owns it
    }
    setPlan(found)
    if (found || other) setPhase('asking')
    else void doKeep(false)
  }

  if (phase === 'asking') {
    return (
      <div data-testid="keep-ask">
        <Ticket padding="compact">
          <div className="flex flex-col gap-2">
            {plan && (
              <p className="text-body-lg text-ink-900" data-testid="keep-ask-plan">
                Your confirmed meal plan ({formatDay(plan.start)} to {formatDay(plan.end)}) owns
                your grocery list. Keeping this adds its {itemCount} item
                {itemCount === 1 ? '' : 's'} to that list. They stay there when the plan changes,
                until you cook this or drop it. The plan itself is not changed.
              </p>
            )}
            {other?.kept && (
              <p className="text-body-lg text-ink-900" data-testid="keep-ask-replace">
                You are already working toward {other.kept.recipe_name} ({other.have ?? 0} of{' '}
                {other.total ?? 0} ingredients in your pantry). Keeping this replaces it: the items
                nothing has been bought for leave your list.
              </p>
            )}
            <div className="flex flex-wrap items-center gap-2">
              <Button variant="secondary" onClick={() => void doKeep(other !== null)}>
                {other ? 'Replace it and keep this' : 'Keep it'}
              </Button>
              <Button variant="ghost" onClick={() => setPhase('idle')}>
                Not now
              </Button>
            </div>
          </div>
        </Ticket>
      </div>
    )
  }

  return (
    <div className="flex flex-wrap items-center gap-3" data-testid="keep-offer">
      <Button
        variant="secondary"
        onClick={() => void start()}
        disabled={phase === 'checking' || phase === 'keeping'}
      >
        {phase === 'keeping' ? 'Keeping…' : 'Keep this recommendation'}
      </Button>
      <span className="text-label text-ink-600">
        Puts its {itemCount} missing item{itemCount === 1 ? '' : 's'} on your grocery list and
        tracks them.
      </span>
      {error && (
        <p role="alert" className="text-label text-signal-negative">
          {error}
        </p>
      )}
    </div>
  )
}
