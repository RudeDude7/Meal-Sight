import { GroceryItemRow } from '@/components/grocery/GroceryItemRow'
import { shoppableSections } from '@/lib/assumedAvailable'
import { Ticket } from '@/components/primitives/Ticket'
import { formatDay } from '@/lib/planDates'
import { useDislikedNames } from '@/lib/useDislikedNames'
import type { AlreadyHave } from '@/types/mealPlan'
import type { GroceryList } from '@/types/pantry'

interface PlanShoppingListProps {
  list: GroceryList | null
  alreadyHave: AlreadyHave[]
  /** Names ticked off. Held with the plan in this browser: the plan's list is not the Grocery page's. */
  checked: string[]
  onToggle: (name: string) => void
  /** The plan is confirmed: its list is on the Grocery page, so only what the pantry already has is shown. */
  hideList?: boolean
}

/**
 * The plan's shopping list: grouped by store section, each line checkable and saying which days it serves, with the
 * staple "verify" note and the "covered by" note for a substituted line, the same rows the Grocery page and a
 * recommendation use. What the pantry already has is separate, so "what do I need to buy" is one list and "what do I
 * already own" another. It is the PLAN's list: it does not replace the Grocery page's active list.
 */
export function PlanShoppingList({
  list,
  alreadyHave,
  checked,
  onToggle,
  hideList = false,
}: PlanShoppingListProps) {
  const sections = shoppableSections(list?.sections ?? [])
  const items = sections.flatMap((section) => section.items)
  const disliked = useDislikedNames(items.map((item) => item.name))
  const ticked = items.filter((item) => checked.includes(item.name)).length
  return (
    <div className="flex flex-col gap-4" data-testid="plan-shopping-list">
      {!hideList && (
        <div>
          <h2 className="text-heading text-ink-900">Need to buy</h2>
          <p className="mt-1 text-label text-steel-400">
            {items.length === 0
              ? 'Nothing: your pantry covers every planned day.'
              : `${ticked} of ${items.length} ticked off. Lines say which days they serve.`}
          </p>
        </div>
      )}

      {sections.map((section) => (
        <Ticket key={section.section}>
          <h3 className="text-heading capitalize text-ink-900">{section.section}</h3>
          <ul className="mt-2 flex flex-col divide-y divide-ink-900/10">
            {section.items.map((item) => (
              <GroceryItemRow
                key={item.name}
                item={item}
                checked={checked.includes(item.name)}
                onToggle={() => onToggle(item.name)}
                disliked={disliked.has(item.name)}
              />
            ))}
          </ul>
        </Ticket>
      ))}

      {alreadyHave.length > 0 && (
        <Ticket padding="compact">
          <details data-testid="already-have">
            <summary className="cursor-pointer text-heading text-ink-900">
              You already have {alreadyHave.length} of what the plan uses
            </summary>
            <ul className="mt-3 flex flex-col divide-y divide-ink-900/10">
              {alreadyHave.map((item) => (
                <li
                  key={item.name}
                  className="flex flex-wrap items-baseline justify-between gap-2 py-1.5"
                >
                  <span className="text-body-lg capitalize text-ink-900">{item.name}</span>
                  <span className="text-label text-steel-400">
                    {item.days.map(formatDay).join(' · ')}
                  </span>
                </li>
              ))}
            </ul>
          </details>
        </Ticket>
      )}
    </div>
  )
}
