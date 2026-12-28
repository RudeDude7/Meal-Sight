import { putPlanGroceryList } from '@/api/grocery'
import { createMealPlan } from '@/api/mealPlan'
import { toRequest } from '@/lib/planSettings'
import {
  loadStoredPlan,
  planEndDate,
  planIsPast,
  planListHash,
  planRecipeNames,
  refreshSpecs,
  saveStoredPlan,
  type StoredPlan,
} from '@/lib/planState'
import { todayIn } from '@/lib/planDates'
import { clientTimezone } from '@/lib/timezone'
import type { MealPlanResult } from '@/types/mealPlan'
import type { GroceryList } from '@/types/pantry'

/** The confirmed plan this list came from, and the same plan worked out against the pantry as it is now. */
export interface StaleList {
  stored: StoredPlan
  fresh: MealPlanResult
}

/**
 * Whether the pantry has moved since this list was derived from the plan. The plan this browser holds is evaluated
 * against the pantry now (every day kept as it is: locked days included, since a lock decides which days are
 * re-planned, not whether the arithmetic runs), and its shopping list is compared with the list the plan carried.
 * Same pantry, same list: null, and no banner. Null too when the list is not this browser's confirmed plan's, when
 * the plan is over, or when the check cannot be made: a missing banner must never read as a promise.
 *
 * This only looks. Nothing is sent: the list is shared, and a list that rewrites itself is a worse surprise than a
 * stale one.
 */
export async function findStaleList(list: GroceryList): Promise<StaleList | null> {
  const stored = loadStoredPlan('active')
  const planId = list.plan?.plan_id
  if (!stored?.confirmed || !planId || stored.confirmed.planId !== planId) return null
  if (planIsPast(stored.plan, todayIn(clientTimezone()))) return null
  try {
    const fresh = await createMealPlan({
      ...toRequest(stored.settings, {
        daySpecs: refreshSpecs(stored.plan),
        days: stored.plan.days.length,
      }),
      timezone: clientTimezone(),
    })
    return planListHash(fresh) === planListHash(stored.plan) ? null : { stored, fresh }
  } catch {
    return null
  }
}

/**
 * The one click: sends the freshly worked out list to the Grocery page (the same plan id updates it in place, hand
 * added lines and ticks are kept by the server) and keeps the plan in this browser in step with it.
 */
export async function updateStaleList(
  { stored, fresh }: StaleList,
  ticked: string[],
): Promise<GroceryList> {
  const confirmed = stored.confirmed
  if (!confirmed) throw new Error('This browser no longer holds the plan this list came from.')
  const saved = await putPlanGroceryList({
    plan_id: confirmed.planId,
    start_date: fresh.start_date,
    end_date: planEndDate(fresh),
    day_count: fresh.days.length,
    recipes: planRecipeNames(fresh),
    sections: fresh.grocery_list?.sections ?? [],
    checked_names: ticked,
    unresolved_days: fresh.days.filter((d) => d.state === 'unavailable').length,
  })
  saveStoredPlan(
    {
      ...stored,
      savedAt: new Date().toISOString(),
      plan: fresh,
      confirmed: { ...confirmed, syncedHash: planListHash(fresh) },
    },
    'active',
  )
  return saved
}
