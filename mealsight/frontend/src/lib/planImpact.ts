import { createMealPlan } from '@/api/mealPlan'
import { listNames } from '@/lib/explore'
import { toRequest } from '@/lib/planSettings'
import {
  daysThatChanged,
  loadStoredPlan,
  planIsPast,
  refreshSpecs,
  type StoredPlan,
} from '@/lib/planState'
import { formatDay, todayIn } from '@/lib/planDates'
import { clientTimezone } from '@/lib/timezone'
import type { MealPlanResult } from '@/types/mealPlan'

const EVALUATE_TIMEOUT_MS = 6000

/**
 * A stored plan evaluated against the pantry, optionally as though some pantry rows were gone. The what-if is read
 * only on the server: nothing is removed by asking.
 */
async function evaluate(
  stored: StoredPlan,
  withoutPantryItemIds: number[] = [],
): Promise<MealPlanResult> {
  const request = {
    ...toRequest(stored.settings, {
      daySpecs: refreshSpecs(stored.plan),
      days: stored.plan.days.length,
      startDate: stored.plan.start_date,
    }),
    timezone: clientTimezone(),
    ...(withoutPantryItemIds.length > 0 ? { without_pantry_item_ids: withoutPantryItemIds } : {}),
  }
  return Promise.race([
    createMealPlan(request),
    new Promise<never>((_, reject) =>
      setTimeout(() => reject(new Error('plan check timed out')), EVALUATE_TIMEOUT_MS),
    ),
  ])
}

/**
 * BEFORE something is taken out of the pantry: which days of the plan(s) this browser holds would read differently
 * without it, one sentence per plan affected, or an empty list. Asked while the confirm is on screen, so the answer
 * is part of the decision and not a note afterwards.
 *
 * It evaluates each plan twice, as it is now and as it would be without those rows, and compares the two, so
 * earlier changes to the pantry that nobody has acted on are not blamed on this removal. The per-day comparison is
 * the one the drift notice uses (planDayDependency): one definition of "the plan depends on it". It covers locked
 * days like any other: a lock decides which days are re-planned, not whether the arithmetic runs.
 *
 * A courtesy that must never get in the way of removing your own food: no plan, a plan that is over, or a check
 * that fails or times out all give an empty list.
 */
export async function planImpactOf(pantryItemIds: number[], what: string): Promise<string[]> {
  if (pantryItemIds.length === 0) return []
  const today = todayIn(clientTimezone())
  const found: ['active' | 'draft', StoredPlan][] = []
  for (const slot of ['active', 'draft'] as const) {
    const stored = loadStoredPlan(slot)
    if (stored && !planIsPast(stored.plan, today)) found.push([slot, stored])
  }
  const sentences: string[] = []
  for (const [slot, stored] of found) {
    try {
      const [before, after] = await Promise.all([evaluate(stored), evaluate(stored, pantryItemIds)])
      const changed = daysThatChanged(before, after)
      if (changed.length === 0) continue
      const dates = changed.flatMap((index) => {
        const day = after.days.find((d) => d.day_index === index)
        return day ? [formatDay(day.date)] : []
      })
      const verb = dates.length === 1 ? 'uses' : 'use'
      sentences.push(
        `${listNames(dates)} of your ${slot === 'draft' ? 'draft plan' : 'plan'} ${verb} ${what}.`,
      )
    } catch {
      // The check is a courtesy.
    }
  }
  return sentences
}
