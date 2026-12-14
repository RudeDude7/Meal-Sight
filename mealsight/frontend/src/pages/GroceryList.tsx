import { useCallback, useEffect, useState } from 'react'

import { ApiError } from '@/api/client'
import { getGroceryList, setItemChecked } from '@/api/grocery'
import { PageError } from '@/components/common/PageError'
import { PageLoading } from '@/components/common/PageLoading'
import { Link } from 'react-router-dom'

import { EmptyState } from '@/components/primitives/EmptyState'
import { Stamp } from '@/components/primitives/Stamp'
import { Ticket } from '@/components/primitives/Ticket'
import { GroceryItemRow } from '@/components/grocery/GroceryItemRow'
import { PLAN_SHARED_LINE } from '@/lib/browserProfile'
import { daysBetween, formatDay, todayIn } from '@/lib/planDates'
import { clientTimezone } from '@/lib/timezone'
import type { GroceryList as GroceryListType } from '@/types/pantry'

export function GroceryList() {
  const [list, setList] = useState<GroceryListType | null>(null)
  const [notFound, setNotFound] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [tickError, setTickError] = useState<string | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    setNotFound(false)
    try {
      const result = await getGroceryList()
      setList(result)
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) {
        setNotFound(true)
      } else {
        setError(err instanceof ApiError ? err.message : 'Could not load your grocery list.')
      }
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  /**
   * Ticks are saved with the list on the server (so they survive a reload and a plan edit, and the meal plan page
   * can say how many are ticked). The tick shows at once and is put back if the save fails.
   */
  async function toggleChecked(name: string): Promise<void> {
    if (!list) return
    const target = !list.sections.some((sec) => sec.items.some((i) => i.name === name && i.checked))
    const mark = (value: boolean) =>
      setList((current) =>
        current
          ? {
              ...current,
              sections: current.sections.map((sec) => ({
                ...sec,
                items: sec.items.map((i) => (i.name === name ? { ...i, checked: value } : i)),
              })),
            }
          : current,
      )
    setTickError(null)
    mark(target)
    try {
      await setItemChecked(list.id, name, target)
    } catch (err) {
      mark(!target)
      setTickError(err instanceof ApiError ? err.message : 'Could not save that tick.')
    }
  }

  if (loading && list === null && !notFound) {
    return (
      <section className="rounded-sm bg-paper-raised p-8">
        <h1 className="text-title text-ink-900">Grocery List</h1>
        <div className="mt-6">
          <PageLoading label="Loading your grocery list…" />
        </div>
      </section>
    )
  }

  if (error) {
    return (
      <section className="rounded-sm bg-paper-raised p-8">
        <h1 className="text-title text-ink-900">Grocery List</h1>
        <div className="mt-6">
          <PageError message={error} onRetry={() => void load()} />
        </div>
      </section>
    )
  }

  if (notFound || !list || (list.sections.length === 0 && !list.plan)) {
    return (
      <section className="rounded-sm bg-paper-raised p-8">
        <h1 className="text-title text-ink-900">Grocery List</h1>
        <div className="mt-6">
          <EmptyState
            illustration="list-pad"
            message="Nothing on your grocery list yet — a list is generated automatically when a recommendation finds ingredients you're missing."
          />
        </div>
      </section>
    )
  }

  return (
    <section className="rounded-sm bg-paper-raised p-8">
      <h1 className="text-title text-ink-900">Grocery List</h1>

      {list.plan && <PlanHeader plan={list.plan} />}
      {tickError && (
        <p role="alert" className="mt-4 text-label text-signal-negative">
          {tickError}
        </p>
      )}

      <div className="mt-6 flex flex-col gap-6">
        {list.sections.length === 0 && (
          <p className="text-body-lg text-ink-600">
            Nothing to buy: your pantry covers every planned day.
          </p>
        )}
        {list.sections.map((section) => (
          <Ticket key={section.section}>
            <h2 className="text-heading capitalize text-ink-900">{section.section}</h2>
            <ul className="mt-2 flex flex-col divide-y divide-ink-900/10">
              {section.items.map((item) => (
                <GroceryItemRow
                  key={item.name}
                  item={item}
                  checked={item.checked}
                  onToggle={() => void toggleChecked(item.name)}
                />
              ))}
            </ul>
          </Ticket>
        ))}
      </div>
    </section>
  )
}

/** Says the list is a meal plan's, which plan, and that the list is shared (the Profile page's own limitation). */
function PlanHeader({ plan }: { plan: NonNullable<GroceryListType['plan']> }) {
  const past = daysBetween(todayIn(clientTimezone()), plan.end_date) < 0
  return (
    <div className="mt-6" data-testid="grocery-plan-header">
      <Ticket padding="compact">
        <div className="flex flex-wrap items-center gap-3">
          <Stamp signal={past ? 'info' : 'positive'}>{past ? 'past plan' : 'meal plan'}</Stamp>
          <p className="text-body-lg text-ink-900">
            From your meal plan, {formatDay(plan.start_date)} to {formatDay(plan.end_date)} (
            {plan.day_count} day{plan.day_count === 1 ? '' : 's'}).{' '}
            <Link to="/meal-plan" className="underline hover:text-ink-600">
              Open the plan
            </Link>
          </p>
        </div>
        <p className="mt-2 text-label text-steel-400">
          {past
            ? 'The plan is over. This list stays until you confirm another plan. '
            : 'Changes to the plan update this list; your ticks are kept. '}
          {PLAN_SHARED_LINE}
        </p>
      </Ticket>
    </div>
  )
}
