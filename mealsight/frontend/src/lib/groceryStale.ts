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
  /** 'pantry': the plan worked out against the pantry now differs from the browser's copy. 'list': only the shared
   * list is out of step with the plan (a plan change not yet sent, or something bought has left the pantry). */
  cause: 'pantry' | 'list'
}

/**
 * Whether the shared list is out of step with the plan as it works out now, whatever the browser's stored copy says.
 * The case it exists for: a line was stocked (off the list), then its pantry row was deleted. The plan needs it again
 * and the browser's copy of the plan never changed (it was worked out without that row too), but the server list
 * still lacks the line. Lines the user took off (dismissed) or bought and still holds are not missing; lines the
 * user added, kept, ticked or marked stocked are not extra. Only the server's list is read; nothing is sent.
 */
export function serverListDiffers(list: GroceryList, fresh: MealPlanResult): boolean {
  if (!list.plan) return false
  const wanted = new Set(
    (fresh.grocery_list?.sections ?? []).flatMap((s) => s.items.map((i) => i.name)),
  )
  const items = list.sections.flatMap((s) => s.items)
  const onList = new Set(items.map((i) => i.name))
  const released = new Set(list.stocked_released ?? [])
  const off = new Set([
    ...(list.plan.dismissed ?? []),
    ...(list.plan.stocked ?? []).filter((n) => !released.has(n)),
  ])
  for (const name of wanted) if (!onList.has(name) && !off.has(name)) return true
  return items.some(
    (i) =>
      !wanted.has(i.name) &&
      !i.manual &&
      !i.for_kept &&
      !i.checked &&
      !i.stocked &&
      !i.dropped_from_plan,
  )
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
    const planMoved = planListHash(fresh) !== planListHash(stored.plan)
    if (planMoved) return { stored, fresh, cause: 'pantry' }
    return serverListDiffers(list, fresh) ? { stored, fresh, cause: 'list' } : null
  } catch {
    return null
  }
}

/**
 * The one click: sends the freshly worked out list to the Grocery page (the same plan id updates it in place, hand
 * added lines and ticks are kept by the server) and keeps the plan in this browser in step with it.
 */
export async function updateStaleList(
  { stored, fresh }: Pick<StaleList, 'stored' | 'fresh'>,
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
    evaluated_at: fresh.evaluated_at ?? null,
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
