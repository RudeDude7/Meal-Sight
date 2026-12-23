import { Button } from '@/components/primitives/Button'
import { Stamp } from '@/components/primitives/Stamp'
import { Ticket } from '@/components/primitives/Ticket'
import { shoppable } from '@/lib/assumedAvailable'
import { planReadiness, runsOutNotes } from '@/lib/planState'
import type { MealPlanResult, Relaxation } from '@/types/mealPlan'

interface PlanReadinessProps {
  plan: MealPlanResult
  busy: boolean
  /** Change one setting (the server tried it and it fills the missing days) and plan again. */
  onRelax: (relaxation: Relaxation) => void
  /** Keep only the days that can be cooked now; the rest become days off. */
  onCookableOnly: () => void
  /** The plan is settled: the note stays, the buttons that would change the plan do not. */
  readOnly?: boolean
}

const plural = (n: number, word: string): string => `${n} ${word}${n === 1 ? '' : 's'}`

/**
 * What this plan honestly is: how many days could be filled at all, how many of those can be cooked from the
 * pantry as it is, and the fewest things to buy for the rest. Shown only when the plan falls short of either;
 * a plan that is all cookable says nothing here. The two ways short are different and are kept apart: days no
 * recipe fits (settings could change) and days that need shopping (the pantry could change).
 */
export function PlanReadiness({
  plan,
  busy,
  onRelax,
  onCookableOnly,
  readOnly = false,
}: PlanReadinessProps) {
  const unfilled = plan.unfilled_days ?? []
  // Read off the days on screen, not from a stored count: see planReadiness.
  const readiness = planReadiness(plan)
  const relaxations = plan.relaxations ?? []
  const shortOnPantry = readiness.cookable_days < readiness.planned_days
  if (unfilled.length === 0 && !shortOnPantry) return null

  const requested = plan.days.filter((d) => d.state !== 'off').length
  const unlock = readiness.unlock
  const runsOut = runsOutNotes(plan)
  // The fewest things to buy: what the days short of an ingredient need, plus whatever else runs out.
  const buyNames = [
    ...new Set([
      ...shoppable(unlock?.steps ?? []).map((b) => b.name),
      ...runsOut.map((r) => r.name),
    ]),
  ]
  // Days that only run out (the pantry has every ingredient at the start) are not unlocked by an ingredient.
  const runsOutDays = new Set(
    plan.days.flatMap((d) =>
      d.state === 'planned' && (d.runs_out ?? []).length > 0 ? [d.day_index] : [],
    ),
  )
  const shortOfIngredients = readiness.needs_shopping_days.some((i) => !runsOutDays.has(i))
  const allFixable = shortOfIngredients ? unlock?.complete === true : true

  return (
    <Ticket padding="compact">
      <div className="flex flex-col gap-3" data-testid="plan-readiness">
        {unfilled.length > 0 && (
          <div data-testid="unfilled-note">
            <div className="flex flex-wrap items-center gap-3">
              <Stamp signal="negative">partial plan</Stamp>
              <p className="text-body-lg text-ink-900">
                Only {plural(requested - unfilled.length, 'day')} of {requested} could be filled: no
                more recipes fit your settings.
              </p>
            </div>
            {readOnly ? null : relaxations.length > 0 ? (
              <ul className="mt-2 flex flex-col gap-2">
                {relaxations.map((r) => (
                  <li
                    key={`${r.kind}:${r.value ?? ''}`}
                    className="flex flex-wrap items-center gap-3"
                  >
                    <Button variant="secondary" onClick={() => onRelax(r)} disabled={busy}>
                      {r.change}
                    </Button>
                    <span className="text-label text-steel-400">
                      {r.fills_days >= r.of_days
                        ? `would fill all ${r.of_days}`
                        : `would fill ${r.fills_days} of ${r.of_days}`}
                    </span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="mt-2 text-label text-steel-400">
                No single change to your settings would fill the rest.
              </p>
            )}
          </div>
        )}

        {shortOnPantry && (
          <div data-testid="shopping-note">
            <p className="text-body-lg text-ink-900">
              <strong>{readiness.cookable_days}</strong> of{' '}
              <strong>{plural(readiness.planned_days, 'day')}</strong> can be cooked from what you
              have.
              {buyNames.length > 0 && allFixable && (
                <>
                  {' '}
                  All {readiness.planned_days} if you buy{' '}
                  <strong>{plural(buyNames.length, 'thing')}</strong>: {buyNames.join(', ')}. (The
                  full shopping list below has {plan.total_distinct_ingredients}; these are the
                  fewest that make every day cookable.)
                </>
              )}
              {unlock && !unlock.complete && shortOfIngredients && (
                <>
                  {' '}
                  Buying{' '}
                  {shoppable(unlock.steps)
                    .map((b) => b.name)
                    .join(', ')}{' '}
                  would make {unlock.cookable_after} of {unlock.recipes} cookable; the rest need
                  more.
                </>
              )}
            </p>
            {runsOut.length > 0 && (
              <ul className="mt-1 flex flex-col gap-1" data-testid="runs-out">
                {runsOut.map((r) => (
                  <li key={r.sentence} className="text-label text-steel-400">
                    {r.sentence}
                  </li>
                ))}
              </ul>
            )}
            {!readOnly && (
              <div className="mt-2 flex flex-wrap items-center gap-3">
                {readiness.cookable_days > 0 && (
                  <Button variant="secondary" onClick={onCookableOnly} disabled={busy}>
                    {`Plan only the ${plural(readiness.cookable_days, 'day')} I can cook`}
                  </Button>
                )}
                <span className="text-label text-steel-400">
                  {readiness.cookable_days > 0 ? 'or keep' : 'Keep'} all {readiness.planned_days}{' '}
                  and buy the list.
                </span>
              </div>
            )}
          </div>
        )}
      </div>
    </Ticket>
  )
}
