import { isIsoDate } from '@/lib/planDates'
import type { PlanSettings } from '@/lib/planSettings'
import type { MealPlanDay, MealPlanResult, PlanDaySpec } from '@/types/mealPlan'

export const PLAN_STORAGE_KEY = 'mealsight.mealplan.v1'

/**
 * What a reload gets back. Kept in the browser (localStorage), like the profile: a plan belongs to the person
 * who made it, and the server's pantry and history are shared by every visitor, so a server-held plan would be
 * everyone's. `locks` are the days the user pinned (by index); the server is told about them on each re-plan.
 */
export interface StoredPlan {
  version: 1
  savedAt: string
  settings: PlanSettings
  plan: MealPlanResult
  locks: number[]
}

function storage(): Storage | null {
  try {
    return typeof localStorage === 'undefined' ? null : localStorage
  } catch {
    return null
  }
}

const isObject = (v: unknown): v is Record<string, unknown> => v !== null && typeof v === 'object'

function validDay(day: unknown): day is MealPlanDay {
  if (!isObject(day)) return false
  if (typeof day.day_index !== 'number' || typeof day.date !== 'string' || !isIsoDate(day.date))
    return false
  if (day.state === 'planned')
    return typeof day.recipe_id === 'string' && typeof day.recipe_name === 'string'
  return day.state === 'off' || day.state === 'unavailable'
}

/** Anything read from storage that is not a plan this version understands is dropped, never half-used. */
export function sanitizeStoredPlan(value: unknown): StoredPlan | null {
  if (!isObject(value) || value.version !== 1) return null
  const { plan, settings, locks } = value
  if (!isObject(plan) || !Array.isArray(plan.days) || plan.days.length === 0) return null
  if (!plan.days.every(validDay)) return null
  if (typeof plan.start_date !== 'string' || !isIsoDate(plan.start_date)) return null
  if (!isObject(settings) || typeof settings.startDate !== 'string') return null
  return {
    version: 1,
    savedAt: typeof value.savedAt === 'string' ? value.savedAt : '',
    settings: settings as unknown as PlanSettings,
    plan: plan as unknown as MealPlanResult,
    locks: Array.isArray(locks) ? locks.filter((n): n is number => Number.isInteger(n)) : [],
  }
}

export function loadStoredPlan(): StoredPlan | null {
  try {
    const raw = storage()?.getItem(PLAN_STORAGE_KEY)
    return raw ? sanitizeStoredPlan(JSON.parse(raw)) : null
  } catch {
    return null
  }
}

export function saveStoredPlan(stored: Omit<StoredPlan, 'version'>): void {
  try {
    storage()?.setItem(PLAN_STORAGE_KEY, JSON.stringify({ version: 1, ...stored }))
  } catch {
    // storage unavailable or full: the plan just does not survive a reload
  }
}

export function clearStoredPlan(): void {
  try {
    storage()?.removeItem(PLAN_STORAGE_KEY)
  } catch {
    // see above
  }
}

// ---- day specs: what to tell the server about each day -------------------------------------------------

const keep = (day: MealPlanDay): PlanDaySpec => {
  if (day.state === 'off') return { state: 'off' }
  return { state: 'locked', recipe_id: day.recipe_id, recipe_name: day.recipe_name }
}

/** Every day kept exactly as it is, except `open` ones (to be chosen again) and `off` ones (not cooking). */
export function specsFor(
  plan: MealPlanResult,
  options: { open?: number[]; off?: number[] } = {},
): PlanDaySpec[] {
  const open = new Set(options.open ?? [])
  const off = new Set(options.off ?? [])
  return plan.days.map((day) => {
    if (off.has(day.day_index)) return { state: 'off' }
    if (open.has(day.day_index)) return { state: 'open' }
    return keep(day)
  })
}

/** Re-choose just one day, keeping all the others. */
export const swapSpecs = (plan: MealPlanResult, index: number): PlanDaySpec[] =>
  specsFor(plan, { open: [index] })

/** Drop one day (eating out), keeping all the others. */
export const removeSpecs = (plan: MealPlanResult, index: number): PlanDaySpec[] =>
  specsFor(plan, { off: [index] })

/** Put an off day back as something to cook, keeping all the others. */
export const addBackSpecs = (plan: MealPlanResult, index: number): PlanDaySpec[] =>
  specsFor(plan, { open: [index] })

/** Keep nothing open at all: the plan is only re-evaluated against the pantry as it is now. */
export const refreshSpecs = (plan: MealPlanResult): PlanDaySpec[] => specsFor(plan)

/** Re-choose every day the user has not locked (off days stay off, and so do removed-recipe days). */
export function regenerateSpecs(plan: MealPlanResult, locks: number[]): PlanDaySpec[] {
  const pinned = new Set(locks)
  const open = plan.days
    .filter((d) => d.state === 'planned' && !pinned.has(d.day_index))
    .map((d) => d.day_index)
  return specsFor(plan, { open })
}

/** The recipes currently in `indices`, so a re-roll does not hand the same ones back. */
export function recipesAt(plan: MealPlanResult, indices: number[]): string[] {
  const wanted = new Set(indices)
  return plan.days.flatMap((d) =>
    d.state === 'planned' && wanted.has(d.day_index) ? [d.recipe_id] : [],
  )
}

/** The days a user can lock: ones that actually have a recipe. */
export function lockableIndices(plan: MealPlanResult): number[] {
  return plan.days.filter((d) => d.state === 'planned').map((d) => d.day_index)
}

export interface PlanDrift {
  /** The pantry's contents differ from when the plan was made. */
  pantryChanged: boolean
  /** Recipes in the plan that the recipe database no longer has. */
  removedRecipes: string[]
  /** To-buy count then and now. */
  buyBefore: number
  buyNow: number
}

/** Compares a stored plan with the same plan re-evaluated now. */
export function planDrift(stored: MealPlanResult, fresh: MealPlanResult): PlanDrift {
  const wasUnavailable = new Set(
    stored.days.filter((d) => d.state === 'unavailable').map((d) => d.day_index),
  )
  return {
    pantryChanged: stored.pantry_fingerprint !== fresh.pantry_fingerprint,
    removedRecipes: fresh.days.flatMap((d) =>
      d.state === 'unavailable' && !wasUnavailable.has(d.day_index)
        ? [d.recipe_name ?? d.recipe_id ?? 'a recipe']
        : [],
    ),
    buyBefore: stored.total_distinct_ingredients,
    buyNow: fresh.total_distinct_ingredients,
  }
}
