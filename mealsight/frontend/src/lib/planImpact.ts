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

type Slot = 'active' | 'draft'

/** A stored plan, evaluated against the pantry as it is right now. */
interface Probed {
  slot: Slot
  stored: StoredPlan
  before: MealPlanResult
}

/** Plans in this browser that could be affected: not over, and not the same plan twice. */
export interface PlanProbe {
  plans: Probed[]
}

const EVALUATE_TIMEOUT_MS = 6000

async function evaluate(stored: StoredPlan): Promise<MealPlanResult> {
  const request = toRequest(stored.settings, {
    daySpecs: refreshSpecs(stored.plan),
    days: stored.plan.days.length,
  })
  return Promise.race([
    createMealPlan(request),
    new Promise<never>((_, reject) =>
      setTimeout(() => reject(new Error('plan check timed out')), EVALUATE_TIMEOUT_MS),
    ),
  ])
}

/**
 * Before something is taken out of the pantry: the plan(s) this browser holds, evaluated against the pantry as it
 * is NOW. Null when there is no plan to be affected (none stored, or each is over), or when the check cannot be
 * made: a courtesy that must never get in the way of removing your own food.
 */
export async function probePlans(): Promise<PlanProbe | null> {
  const today = todayIn(clientTimezone())
  const found: [Slot, StoredPlan][] = []
  for (const slot of ['active', 'draft'] as const) {
    const stored = loadStoredPlan(slot)
    if (stored && !planIsPast(stored.plan, today)) found.push([slot, stored])
  }
  if (found.length === 0) return null
  try {
    const plans = await Promise.all(
      found.map(async ([slot, stored]) => ({ slot, stored, before: await evaluate(stored) })),
    )
    return { plans }
  } catch {
    return null
  }
}

/**
 * After the removal: the same plans evaluated again, and the days that read differently now are the days that used
 * what was removed. It compares before with after, never the stored plan with now, so earlier changes to the pantry
 * that nobody has acted on yet are not blamed on this removal. The per-day comparison is the one the drift notice
 * uses (planDayDependency), so there is a single definition of "the plan depends on it".
 *
 * Returns one sentence per plan affected, or an empty list: nothing is said when no plan day is touched.
 */
export async function describePlanImpact(probe: PlanProbe | null, what: string): Promise<string[]> {
  if (!probe) return []
  const sentences: string[] = []
  for (const { slot, stored, before } of probe.plans) {
    try {
      const after = await evaluate(stored)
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
