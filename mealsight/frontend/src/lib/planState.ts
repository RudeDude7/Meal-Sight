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
  /** Days cooked, by day index: a REFERENCE to the meal the server logged (the server is the record). */
  cooked: Record<string, CookedRecord>
  /** Shopping list lines ticked off, by name. Kept here because the plan, and so its list, is the browser's. */
  checked: string[]
}

/** What the plan remembers about a cooked day: which server meal it is, and when. */
export interface CookedRecord {
  meal_id: number
  cooked_at: string
  rating: number | null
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
  return (
    day.state === 'off' ||
    day.state === 'unavailable' ||
    day.state === 'done' ||
    day.state === 'unfilled' ||
    day.state === 'leftover'
  )
}

function sanitizeCooked(value: unknown): Record<string, CookedRecord> {
  if (!isObject(value)) return {}
  const out: Record<string, CookedRecord> = {}
  for (const [key, record] of Object.entries(value)) {
    if (
      !isObject(record) ||
      typeof record.meal_id !== 'number' ||
      typeof record.cooked_at !== 'string'
    )
      continue
    out[key] = {
      meal_id: record.meal_id,
      cooked_at: record.cooked_at,
      rating: typeof record.rating === 'number' ? record.rating : null,
    }
  }
  return out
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
    // A plan saved before these existed has none of them: default, never crash on undefined.
    plan: {
      shared_ingredients: [],
      purchases_saved: 0,
      already_have: [],
      ...plan,
    } as unknown as MealPlanResult,
    locks: Array.isArray(locks) ? locks.filter((n): n is number => Number.isInteger(n)) : [],
    cooked: sanitizeCooked(value.cooked),
    checked: Array.isArray(value.checked)
      ? value.checked.filter((c): c is string => typeof c === 'string')
      : [],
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
  // A day nothing could fill is tried again: the pantry or the settings may have changed.
  if (day.state === 'unfilled') return { state: 'open' }
  if (day.state === 'leftover') return { state: 'leftover', source_index: day.source_index }
  if (day.state === 'done')
    return { state: 'done', recipe_id: day.recipe_id, recipe_name: day.recipe_name }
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

// ---- cooking a planned day ------------------------------------------------------------------------------

/** The plan with one planned day turned into a cooked one, right away, before anything is recomputed. */
export function markCooked(plan: MealPlanResult, index: number): MealPlanResult {
  return {
    ...plan,
    days: plan.days.map((day): MealPlanDay => {
      if (day.day_index !== index || day.state !== 'planned') return day
      return {
        state: 'done',
        day_index: day.day_index,
        date: day.date,
        locked: true,
        recipe_id: day.recipe_id,
        recipe_name: day.recipe_name,
        cuisine: day.cuisine,
        servings: day.servings,
      }
    }),
  }
}

export interface AffectedDay {
  index: number
  date: string
  recipeName: string
  /** What this day needs now that it did not before (the pantry no longer has it). */
  newlyMissing: string[]
  /** It could be cooked from the pantry before, and no longer can be. */
  nowUncookable: boolean
  /** The user pinned it: a re-plan will leave it exactly as it is. */
  locked: boolean
}

/**
 * Which LATER days a cook broke: the plan as it was against the same plan re-evaluated against the pantry now.
 * A day is affected when it gained something it has to buy, or stopped being cookable. Earlier days and the
 * cooked day itself are not looked at. Matching is by name, so this sees an ingredient being USED UP (the
 * pantry row gone), not one merely getting lower; that limit is the matcher's, not this function's.
 */
export function affectedDays(
  before: MealPlanResult,
  after: MealPlanResult,
  cookedIndex: number,
  locks: number[],
): AffectedDay[] {
  const out: AffectedDay[] = []
  for (const day of before.days) {
    if (day.state !== 'planned' || day.day_index <= cookedIndex) continue
    const now = after.days.find((d) => d.day_index === day.day_index)
    if (!now || now.state !== 'planned') continue
    const had = new Set(day.missing_ingredient_names)
    const newlyMissing = now.missing_ingredient_names.filter((name) => !had.has(name))
    const nowUncookable = day.can_cook && !now.can_cook
    if (newlyMissing.length === 0 && !nowUncookable) continue
    out.push({
      index: day.day_index,
      date: day.date,
      recipeName: day.recipe_name,
      newlyMissing,
      nowUncookable,
      locked: locks.includes(day.day_index),
    })
  }
  return out
}

// ---- partial plans: choosing the smaller version ---------------------------------------------------------

/** The days that could not be cooked from the pantry as it is, plus the ones nothing could fill. */
export function shoppingDays(plan: MealPlanResult): number[] {
  return plan.days
    .filter((d) => (d.state === 'planned' && !d.can_cook) || d.state === 'unfilled')
    .map((d) => d.day_index)
}

/** The smaller plan: every day that needs shopping (or could not be filled) becomes a day off, the rest kept. */
export function cookableOnlySpecs(plan: MealPlanResult): PlanDaySpec[] {
  const shopping = new Set(shoppingDays(plan))
  // A day that eats a dropped day's leftovers has nothing left to eat.
  const eatsDropped = plan.days.flatMap((d) =>
    d.state === 'leftover' && shopping.has(d.source_index) ? [d.day_index] : [],
  )
  return specsFor(plan, { off: [...shopping, ...eatsDropped] })
}

// ---- variety across plans: what earlier plans showed -------------------------------------------------------

export const SEEN_STORAGE_KEY = 'mealsight.plans.seen.v1'
/** Matches the longest variety window on the server (28 days); older sightings carry no weight there. */
const SEEN_KEEP_DAYS = 28
const SEEN_MAX = 120

export interface SeenRecipe {
  recipe_id: string
  shown_on: string
}

export function loadSeenRecipes(): SeenRecipe[] {
  try {
    const raw = storage()?.getItem(SEEN_STORAGE_KEY)
    const parsed: unknown = raw ? JSON.parse(raw) : []
    if (!Array.isArray(parsed)) return []
    return parsed.filter(
      (r): r is SeenRecipe =>
        isObject(r) &&
        typeof r.recipe_id === 'string' &&
        typeof r.shown_on === 'string' &&
        isIsoDate(r.shown_on),
    )
  } catch {
    return []
  }
}

/** Remember the recipes a NEWLY generated plan showed, dropping sightings too old to matter. */
export function rememberPlan(plan: MealPlanResult, today: string): void {
  try {
    const cutoff = new Date(`${today}T00:00:00Z`).getTime() - SEEN_KEEP_DAYS * 86_400_000
    const added = plan.days.flatMap((d) =>
      d.state === 'planned' ? [{ recipe_id: d.recipe_id, shown_on: today }] : [],
    )
    const kept = loadSeenRecipes().filter(
      (r) => new Date(`${r.shown_on}T00:00:00Z`).getTime() >= cutoff,
    )
    storage()?.setItem(SEEN_STORAGE_KEY, JSON.stringify([...added, ...kept].slice(0, SEEN_MAX)))
  } catch {
    // storage unavailable: the next plan just has less to vary from
  }
}

// ---- leftovers: cook once, eat twice -----------------------------------------------------------------------

/** Mirrors mealsight.planning.leftovers: one cook covers at most this many leftover days, within this many days. */
export const MAX_LEFTOVER_DAYS = 2
export const MAX_LEFTOVER_GAP = 3

export interface LeftoverOffer {
  /** The day that would become leftovers, or null when none can. */
  target: number | null
  /** Why not, in words, when it is worth saying (the cook already covers as many days as it can). */
  reason: string | null
}

/**
 * Can this planned day cover another day's meal, and which day would that be? The day right after it (and after any
 * leftovers it already covers), and only a day the user has not settled: a cooked or locked day is never turned into
 * leftovers behind their back.
 */
export function leftoverOffer(plan: MealPlanResult, index: number, locks: number[]): LeftoverOffer {
  const source = plan.days[index]
  if (!source || source.state !== 'planned') return { target: null, reason: null }
  const have = plan.days.filter((d) => d.state === 'leftover' && d.source_index === index).length
  if (have >= MAX_LEFTOVER_DAYS)
    return { target: null, reason: `One cook covers at most ${MAX_LEFTOVER_DAYS + 1} days.` }
  const next = plan.days[index + have + 1]
  if (!next) return { target: null, reason: 'No later day in this plan.' }
  if (next.day_index - index > MAX_LEFTOVER_GAP)
    return { target: null, reason: 'Too long after the cook.' }
  const free =
    next.state === 'off' ||
    next.state === 'unfilled' ||
    (next.state === 'planned' && !locks.includes(next.day_index))
  return free ? { target: next.day_index, reason: null } : { target: null, reason: null }
}

/** The plan with `target` turned into leftovers of `source`, every other day kept as it is. */
export function leftoverSpecs(plan: MealPlanResult, source: number, target: number): PlanDaySpec[] {
  return specsFor(plan).map((spec, i) =>
    i === target ? { state: 'leftover', source_index: source } : spec,
  )
}
