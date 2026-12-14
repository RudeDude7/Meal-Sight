import { Ticket } from '@/components/primitives/Ticket'
import { formatDay } from '@/lib/planDates'
import type { SharedIngredient } from '@/types/mealPlan'

interface SharedIngredientsProps {
  shared: SharedIngredient[]
  /** How many fewer lines are bought than if every day bought its own. */
  purchasesSaved: number
}

/**
 * The planner's own claim, shown: the ingredients bought once that more than one day uses, and which days. "One
 * parsley - Tue Dec 15, Thu Dec 17, Sat Dec 19" is the optimization proving itself, where before it was a number in a
 * report. Worked out from the day assignments, not an estimate: every line here really is on the list once.
 */
export function SharedIngredients({ shared, purchasesSaved }: SharedIngredientsProps) {
  return (
    <Ticket>
      <h2 className="text-heading text-ink-900">Bought once, used more than once</h2>
      {shared.length === 0 ? (
        <p className="mt-2 text-body-lg text-ink-600" data-testid="shared-none">
          No ingredient is shared between days this time, so each one is bought for a single day.
        </p>
      ) : (
        <>
          <p className="mt-1 text-label text-steel-400" data-testid="shared-summary">
            Buying these once instead of for each day saves {purchasesSaved}{' '}
            {purchasesSaved === 1 ? 'purchase' : 'purchases'}.
          </p>
          <ul className="mt-3 flex flex-col divide-y divide-ink-900/10">
            {shared.map((item) => (
              <li
                key={item.name}
                className="flex flex-wrap items-baseline justify-between gap-2 py-2"
                data-testid="shared-row"
              >
                <span className="text-body-lg capitalize text-ink-900">
                  {item.name}
                  {item.covered && <span className="text-label text-steel-400"> (covered)</span>}
                </span>
                <span className="text-label text-signal-active">
                  {item.days.map(formatDay).join(' · ')}
                </span>
              </li>
            ))}
          </ul>
        </>
      )}
    </Ticket>
  )
}
