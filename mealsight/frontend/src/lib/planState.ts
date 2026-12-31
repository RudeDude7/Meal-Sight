import { countNoun } from '@/lib/plurals'
import { addDays, daysBetween, formatDay, isIsoDate } from '@/lib/planDates'
import { shoppableSections } from '@/lib/assumedAvailable'
import { formatCount } from '@/lib/countText'
import { notSplitWords } from '@/lib/cookDisplay'
import type { PlanSettings } from '@/lib/planSettings'
import type {
  MealPlanDay,
  MealPlanResult,
  PlanDaySpec,
  PlannedDay,
  LeftoverOption,
  Readiness,
  RunsOut,
} from '@/types/mealPlan'
import type { DeductedIngredient, SkippedIngredient } from '@/types/cook'
import type { GroceryList, ReconcileSummary } from '@/types/pantry'

/** The plan being worked on and not yet confirmed (a draft). */
export const PLAN_STORAGE_KEY = 'mealsight.mealplan.v1'
/** The one confirmed plan: its shopping list is the Grocery page's list. A new draft never touches it. */
export const ACTIVE_PLAN_STORAGE_KEY = 'mealsight.mealplan.active.v1'

export type PlanSlot = 'draft' | 'active'
const slotKey = (slot: PlanSlot): string =>
  slot === 'active' ? ACTIVE_PLAN_STORAGE_KEY : PLAN_STORAGE_KEY

/** The storage key a slot lives under (the page listens for other tabs changing it: see lib/planSync). */
export const planSlotKey = slotKey

/** Set on a confirmed plan: the id its grocery list carries, and when it was confirmed. */
export interface ConfirmedInfo {
  planId: string
  confirmedAt: string
  /**
   * A short fingerprint (planListHash) of the shopping list the Grocery page was last sent. The plan on screen can
   * differ from it: that difference is the pending change the banner offers to send. Absent on a plan confirmed
   * before this existed, which is read as in step.
   */
  syncedHash?: string
}

/**
 * The most recipes a plan remembers having re-rolled away from. It has to hold the whole recipe corpus (250 recipes
 * when this was written), because the page can only exclude a recipe it remembers: past the cap the oldest are
 * forgotten and the re-roll cycles again. The server's request limit (MAX_EXCLUDED_RECIPES in the meal plan
 * router) must take this many plus the days being replaced; tests/test_api/test_exclusion_limit.py fails if the
 * corpus outgrows this or the two stop agreeing.
 */
export const ROLLED_PAST_LIMIT = 300

/** The remembered recipes, each once, the most recently rolled away from kept when there are too many. */
export function capRolledPast(recipeIds: string[]): string[] {
  const unique = [...new Set([...recipeIds].reverse())].reverse()
  return unique.slice(-ROLLED_PAST_LIMIT)
}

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
  /** Present once the plan is confirmed (and stored in the active slot). */
  confirmed?: ConfirmedInfo
  /**
   * Recipes this plan's re-rolls have already shown and moved away from, so another re-roll does not hand one back
   * (see rolledPastAfter). Kept with the plan: a reload does not restart the cycle. A new plan starts empty; a plan
   * stored before this existed has none.
   */
  rolledPast?: string[]
}

/** What the plan remembers about a cooked day: which server meal it is, and when. */
export interface CookedRecord {
  meal_id: number
  cooked_at: string
  rating: number | null
  /** What cooking did to the pantry, as the cook returned it: the same receipt every other surface shows. */
  receipt?: { deducted: DeductedIngredient[]; skipped: SkippedIngredient[] }
  /**
   * The cook was a repeat of one already logged: nothing was recorded or taken off the pantry this time, so there is
   * no receipt, and the day says so rather than describing a deduction that did not happen.
   */
  replayed?: boolean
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
      ...(record.replayed === true ? { replayed: true } : {}),
      ...(isObject(record.receipt) &&
      Array.isArray(record.receipt.deducted) &&
      Array.isArray(record.receipt.skipped)
        ? { receipt: record.receipt as unknown as NonNullable<CookedRecord['receipt']> }
        : {}),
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
    rolledPast: Array.isArray(value.rolledPast)
      ? capRolledPast(value.rolledPast.filter((r): r is string => typeof r === 'string'))
      : [],
    checked: Array.isArray(value.checked)
      ? value.checked.filter((c): c is string => typeof c === 'string')
      : [],
    ...(isObject(value.confirmed) &&
    typeof value.confirmed.planId === 'string' &&
    typeof value.confirmed.confirmedAt === 'string'
      ? {
          confirmed: {
            planId: value.confirmed.planId,
            confirmedAt: value.confirmed.confirmedAt,
            ...(typeof value.confirmed.syncedHash === 'string'
              ? { syncedHash: value.confirmed.syncedHash }
              : {}),
          },
        }
      : {}),
  }
}

export function loadStoredPlan(slot: PlanSlot = 'draft'): StoredPlan | null {
  try {
    const raw = storage()?.getItem(slotKey(slot))
    return raw ? sanitizeStoredPlan(JSON.parse(raw)) : null
  } catch {
    return null
  }
}

export function saveStoredPlan(
  stored: Omit<StoredPlan, 'version'>,
  slot: PlanSlot = 'draft',
): void {
  try {
    storage()?.setItem(slotKey(slot), JSON.stringify({ version: 1, ...stored }))
  } catch {
    // storage unavailable or full: the plan just does not survive a reload
  }
}

export function clearStoredPlan(slot: PlanSlot = 'draft'): void {
  try {
    storage()?.removeItem(slotKey(slot))
  } catch {
    // see above
  }
}

// ---- day specs: what to tell the server about each day -------------------------------------------------

/**
 * What one eating day of a cook day was planned for: the server's figure, or, for a plan stored before the server
 * sent it, worked back from what the cook makes (portions, once more for each leftover day eating from it).
 */
export function portionsOf(day: PlannedDay): number {
  if (day.portions) return day.portions
  return Math.max(1, Math.round(day.servings / (1 + (day.leftover_days?.length ?? 0))))
}

const keep = (day: MealPlanDay): PlanDaySpec => {
  if (day.state === 'off') return { state: 'off' }
  // A day nothing could fill is tried again: the pantry or the settings may have changed.
  if (day.state === 'unfilled') return { state: 'open' }
  if (day.state === 'leftover') return { state: 'leftover', source_index: day.source_index }
  // Kept days carry their own servings: changing the plan's default must not change a day nobody re-planned.
  if (day.state === 'done')
    return {
      state: 'done',
      recipe_id: day.recipe_id,
      recipe_name: day.recipe_name,
      servings: day.servings,
      ...(day.still_needed && day.still_needed.length > 0
        ? { still_needed: day.still_needed }
        : {}),
    }
  return {
    state: 'locked',
    recipe_id: day.recipe_id,
    recipe_name: day.recipe_name,
    ...(day.state === 'planned' ? { servings: portionsOf(day) } : {}),
  }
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

/**
 * Re-choose every day the user has not locked (off days stay off, and so do removed-recipe days). A cook day with
 * leftovers is one pairing with the day that eats them: re-rolling half of it would leave the leftover day eating
 * a dish nobody chose, so a pairing is held as it is. To re-roll it, the user removes the leftover day first.
 */
export function regenerateSpecs(plan: MealPlanResult, locks: number[]): PlanDaySpec[] {
  return specsFor(plan, { open: rerollDays(plan, locks).open })
}

/**
 * What a re-roll would touch, and why the rest stays. `open` are the cooking days it re-chooses; `held` are
 * unlocked cook days that stay because a leftover day eats from them; `locked` are the cooking days the user
 * pinned. Days no recipe could fill are retried by a re-roll too, so they count as something to re-roll.
 */
export function rerollDays(
  plan: MealPlanResult,
  locks: number[],
): { open: number[]; held: number[]; locked: number[]; unfilled: number[] } {
  const pinned = new Set(locks)
  const cooksForLeftovers = new Set(
    plan.days.flatMap((d) => (d.state === 'leftover' ? [d.source_index] : [])),
  )
  const planned = plan.days.filter((d) => d.state === 'planned')
  return {
    open: planned
      .filter((d) => !pinned.has(d.day_index) && !cooksForLeftovers.has(d.day_index))
      .map((d) => d.day_index),
    held: planned
      .filter((d) => !pinned.has(d.day_index) && cooksForLeftovers.has(d.day_index))
      .map((d) => d.day_index),
    locked: planned.filter((d) => pinned.has(d.day_index)).map((d) => d.day_index),
    unfilled: plan.days.filter((d) => d.state === 'unfilled').map((d) => d.day_index),
  }
}

export interface RerollSummary {
  locked: number
  /** Days a re-roll would re-choose (or retry, for a day nothing could fill). */
  rerollable: number
  held: number
  /** Why the button is disabled, in a sentence, or null when there is something to re-roll. */
  reason: string | null
}

/** What the re-roll button says about itself: the counts, and the reason when it cannot do anything. */
export function rerollSummary(plan: MealPlanResult, locks: number[]): RerollSummary {
  const { open, held, locked, unfilled } = rerollDays(plan, locks)
  const rerollable = open.length + unfilled.length
  let reason: string | null = null
  if (rerollable === 0) {
    if (locked.length > 0 && held.length > 0)
      reason =
        'Nothing to re-roll: every cooking day is locked or has leftovers. Unlock a day, or remove its leftover day to free the cook.'
    else if (locked.length > 0)
      reason = 'Nothing to re-roll: every cooking day is locked. Unlock a day to re-roll it.'
    else if (held.length > 0)
      reason =
        'Nothing to re-roll: every cooking day has leftovers. Remove a leftover day to free its cook.'
    else reason = 'Nothing to re-roll: there is no cooking day left to re-roll.'
  }
  return { locked: locked.length, rerollable, held: held.length, reason }
}

/**
 * The recipes remembered after a re-roll that replaced `replaced`. When the server could not fill the days with
 * everything remembered excluded, the memory is started again (`restarted`), holding only what was just replaced.
 */
export function rolledPastAfter(
  remembered: string[],
  replaced: string[],
  restarted: boolean,
): string[] {
  return capRolledPast(restarted ? replaced : [...remembered, ...replaced])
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
  /** Something the plan shows, and that depends on the pantry, would read differently now (see planDependencies). */
  pantryChanged: boolean
  /** Recipes in the plan that the recipe database no longer has. */
  removedRecipes: string[]
  /** To-buy count then and now. */
  buyBefore: number
  buyNow: number
}

/**
 * Everything on a plan that comes from the pantry, as one fingerprint: for each cooked day whether it can be
 * cooked, what it lacks, what runs out and where (now, and once the days waiting on a purchase are cooked), which
 * measured lines are short, which expiring items it uses; the shopping list as written; the fewest things to buy.
 *
 * A stored plan is compared with the same plan evaluated now on THIS, not on a hash of the pantry. The pantry is
 * large and most edits to it mean nothing to a plan: hashing every quantity would raise the notice on any change
 * and a notice that always shows is read by no one, while hashing only names missed a change from four eggs to
 * one. Comparing what the plan would SHOW answers the right question directly (has anything this plan displays
 * moved?), needs no list of what a plan depends on that could fall out of date, and also notices a plan saved in an
 * older form (its shopping list is written differently), which is what refreshes it.
 */
const gone = (runs: RunsOut[] | undefined): (string | number)[][] =>
  (runs ?? []).map((r) => [r.name, r.need, r.left])

/** One day's part of that fingerprint: what a day shows that comes from the pantry. Also how a removal is tied to
 * the days it touches (see lib/planImpact), so "the plan depends on this" has ONE definition. */
export function planDayDependency(day: MealPlanDay): string {
  return JSON.stringify(
    day.state === 'planned'
      ? [
          day.day_index,
          day.can_cook,
          day.missing_ingredient_names,
          gone(day.runs_out),
          gone(day.runs_out_when_cooked),
          [
            day.sufficiency?.checked_count ?? null,
            day.sufficiency?.not_checked_count ?? null,
            (day.sufficiency?.short ?? []).map((line) => line.note),
          ],
          day.expiring_uses.map((use) => `${use.name}:${use.expires_on}`),
        ]
      : [day.day_index, day.state],
  )
}

/** The days (by index) that read differently in `after` than in `before`: the same plan evaluated twice. */
export function daysThatChanged(before: MealPlanResult, after: MealPlanResult): number[] {
  const was = new Map(before.days.map((d) => [d.day_index, planDayDependency(d)]))
  return after.days.flatMap((d) =>
    was.get(d.day_index) === planDayDependency(d) ? [] : [d.day_index],
  )
}

export function planDependencies(plan: MealPlanResult): string {
  const days = plan.days.map((day) => planDayDependency(day))
  const list = (plan.grocery_list?.sections ?? []).map((section) =>
    section.items.map((item) => [
      item.name,
      item.quantity_text ?? null,
      item.amount_text ?? null,
      item.needed_on ?? [],
    ]),
  )
  const buy = (plan.readiness?.unlock?.steps ?? []).map((step) => step.name)
  const text = JSON.stringify([days, list, buy, plan.readiness?.needs_shopping_days ?? []])
  let hash = 5381
  for (let i = 0; i < text.length; i += 1) hash = ((hash << 5) + hash + text.charCodeAt(i)) | 0
  return (hash >>> 0).toString(16)
}

/** Compares a stored plan with the same plan re-evaluated now. */
export function planDrift(stored: MealPlanResult, fresh: MealPlanResult): PlanDrift {
  const wasUnavailable = new Set(
    stored.days.filter((d) => d.state === 'unavailable').map((d) => d.day_index),
  )
  return {
    pantryChanged: planDependencies(stored) !== planDependencies(fresh),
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

/**
 * The plan with one planned day turned into a cooked one, right away, before anything is recomputed. `servingsMade`
 * is what the meal history recorded for it: the day shows that, never the plan's number.
 */
export function markCooked(
  plan: MealPlanResult,
  index: number,
  servingsMade?: number,
): MealPlanResult {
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
        servings: servingsMade ?? day.servings,
        // A cook only takes off what the pantry holds: what this day was missing is still something to buy.
        ...(day.missing_ingredient_names.length > 0
          ? { still_needed: day.missing_ingredient_names }
          : {}),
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

/**
 * How much of the plan the pantry can cook, read off the days themselves every time it is needed. It is never stored
 * or carried over from an earlier answer, so it cannot disagree with the days on screen: a day swapped, removed,
 * added, cooked or turned into leftovers changes it at once, before any server answer arrives. The server's own
 * "fewest things to buy" (unlock) describes a particular set of shopping days, so it is passed on only while that
 * set is still the set on screen.
 */
export function planReadiness(plan: MealPlanResult): Readiness {
  const planned = plan.days.filter((d) => d.state === 'planned')
  const needs = planned.filter((d) => !d.can_cook).map((d) => d.day_index)
  const server = plan.readiness
  const sameShopping =
    server !== undefined &&
    server.needs_shopping_days.length === needs.length &&
    server.needs_shopping_days.every((i, n) => i === needs[n])
  return {
    planned_days: planned.length,
    cookable_days: planned.length - needs.length,
    needs_shopping_days: needs,
    ...(sameShopping && server.unlock ? { unlock: server.unlock } : {}),
  }
}

// A line with no unit is a count: it reads in eighths like the recipe ("1/4"), not as a rounded decimal ("0.3").
const amount = (n: number, unit: string | null): string =>
  unit ? `${Number.isInteger(n) ? n : Number(n.toFixed(1))} ${unit}` : formatCount(n)

/**
 * What runs out across the plan once every day is cooked (a day waiting on a purchase takes its share too, so
 * this is what to buy, not only what is short today), in the voice of the shortfall note: the ingredient, the day, how much it
 * needs and what the earlier days left ("Eggs runs out on Tue Dec 15: it needs 2 and 0 are left after Mon
 * Dec 14."). One sentence per day, in day order.
 */
export function runsOutNotes(plan: MealPlanResult): { name: string; sentence: string }[] {
  const dates = new Map(plan.days.map((d) => [d.day_index, d.date]))
  return plan.days.flatMap((d) =>
    d.state !== 'planned'
      ? []
      : (d.runs_out_when_cooked ?? d.runs_out ?? []).map((r: RunsOut) => {
          const after = r.used_by
            .map((i) => dates.get(i))
            .filter((x): x is string => x !== undefined)
          return {
            name: r.name,
            sentence:
              `${r.name} runs out on ${formatDay(d.date)}: it needs ${r.approximate ? 'about ' : ''}${amount(r.need, r.unit)}` +
              (r.exact_need != null
                ? ` (the recipe says ${formatCount(r.exact_need)}, and ${notSplitWords(r.name, r.unit)})`
                : '') +
              ' and ' +
              `${amount(r.left, r.unit)} ${(r.left === 1 || (r.left > 0 && r.left < 1)) && !r.unit ? 'is' : 'are'} left` +
              (after.length > 0 ? ` after ${after.map(formatDay).join(' and ')}.` : '.'),
          }
        }),
  )
}

/** The days that could not be cooked from the pantry as it is, plus the ones nothing could fill. */
export function shoppingDays(plan: MealPlanResult): number[] {
  return plan.days
    .filter((d) => (d.state === 'planned' && !d.can_cook) || d.state === 'unfilled')
    .map((d) => d.day_index)
}

/**
 * The smaller plan: every day that needs shopping (or could not be filled) becomes a day off, the rest kept.
 * `keepLocked` names locked days that need shopping and are kept anyway (the user was asked): a lock is never
 * dropped by a bulk action without a yes.
 */
export function cookableOnlySpecs(plan: MealPlanResult, keepLocked: number[] = []): PlanDaySpec[] {
  const kept = new Set(keepLocked)
  const shopping = new Set(shoppingDays(plan).filter((i) => !kept.has(i)))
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

// Which days may become leftovers is the SERVER's rule (mealsight/planning/leftovers.py), delivered with every plan as
// each cook day's `leftover_options`. Nothing here restates it: the page reads the list and shows it.

/** The plan with `target` turned into leftovers of `source`, every other day kept as it is. */
export function leftoverSpecs(plan: MealPlanResult, source: number, target: number): PlanDaySpec[] {
  return specsFor(plan).map((spec, i) =>
    i === target ? { state: 'leftover', source_index: source } : spec,
  )
}

/**
 * The plan with the leftover day `from` MOVED to `target`: `target` becomes leftovers of the same cook, and `from` is
 * planned again (open). The cook keeps one leftover day, so its servings do not change. Adding another leftover day
 * to the same cook is `leftoverSpecs`; this is the other thing.
 */
export function moveLeftoverSpecs(
  plan: MealPlanResult,
  from: number,
  target: number,
): PlanDaySpec[] {
  const day = plan.days.find((d) => d.day_index === from)
  const source = day?.state === 'leftover' ? day.source_index : undefined
  return specsFor(plan).map((spec, i) => {
    if (i === from) return { state: 'open' }
    if (i === target) return { state: 'leftover', source_index: source }
    return spec
  })
}

/**
 * The days a leftover can go to, and the reason there are none. The server's list leaves the user's locks to the
 * page, because a lock changes without a request: so it is applied here, every time, and when it is the locks that
 * empty the list the reason says so and names the days. Otherwise the server's own reason is shown.
 */
export function leftoverChoice(
  options: LeftoverOption[] | undefined,
  serverReason: string | null | undefined,
  locks: number[],
): { options: LeftoverOption[]; reason: string | null } {
  const all = options ?? []
  const free = all.filter((option) => !locks.includes(option.day_index))
  if (free.length > 0) return { options: free, reason: null }
  // Nothing is free, so every day the server offered is one the user has locked.
  if (all.length > 0)
    return {
      options: [],
      reason: `Every day it could feed is locked (${all.map((o) => formatDay(o.date)).join(', ')}). Unlock one to eat the leftovers then.`,
    }
  return { options: [], reason: serverReason ?? null }
}

// ---- confirming a plan -----------------------------------------------------------------------------------

/** The last date of the plan (YYYY-MM-DD). */
export const planEndDate = (plan: MealPlanResult): string =>
  addDays(plan.start_date, plan.days.length - 1)

/** A plan is past once its last day has gone by. It is never deleted for that. */
export const planIsPast = (plan: MealPlanResult, today: string): boolean =>
  daysBetween(today, planEndDate(plan)) < 0

/** The recipes the plan cooks, in day order, without repeats (leftover days name the same recipe again). */
export function planRecipeNames(plan: MealPlanResult): string[] {
  const names = plan.days.flatMap((d) =>
    (d.state === 'planned' || d.state === 'done') && d.recipe_name ? [d.recipe_name] : [],
  )
  return [...new Set(names)]
}

/**
 * Everything the Grocery list is made from. A confirmed plan is sent to the server again only when this changes,
 * so a swap that leaves the shopping list alone does not rewrite it.
 */
export function planListSignature(plan: MealPlanResult): string {
  return JSON.stringify([
    plan.start_date,
    plan.days.length,
    planRecipeNames(plan),
    (plan.grocery_list?.sections ?? []).map((s) =>
      s.items.map((i) => [i.name, i.quantity_text ?? i.quantities, i.needed_on ?? []]),
    ),
  ])
}

const items = (n: number): string => countNoun(n, 'item')

/**
 * What updating the Grocery list from a changed plan did, in a sentence a person can check against the list:
 * the count of what was removed and which, what was kept because it was bought, what is already in the pantry
 * and stays there, and what is new.
 */
export function describeReconcile(summary: ReconcileSummary): string {
  const parts: string[] = []
  if (summary.removed.length > 0)
    parts.push(
      `${items(summary.removed.length)} nobody had bought and the plan no longer needs ${summary.removed.length === 1 ? 'was' : 'were'} removed (${summary.removed.join(', ')})`,
    )
  if (summary.kept_bought.length > 0)
    parts.push(
      `${items(summary.kept_bought.length)} you had ticked as bought ${summary.kept_bought.length === 1 ? 'is' : 'are'} kept and marked as no longer in the plan (${summary.kept_bought.join(', ')})`,
    )
  const more = summary.increased ?? []
  if (more.length > 0)
    parts.push(
      `${items(more.length)} you had ticked as bought ${more.length === 1 ? 'is' : 'are'} now needed in a larger quantity, so ${more.length === 1 ? 'it is' : 'they are'} marked to check (${more.join(', ')})`,
    )
  if (summary.in_pantry.length > 0)
    parts.push(
      `${items(summary.in_pantry.length)} already in your pantry stay${summary.in_pantry.length === 1 ? 's' : ''} there (${summary.in_pantry.join(', ')})`,
    )
  const rest = summary.remainder ?? []
  if (rest.length > 0)
    parts.push(
      `${items(rest.length)} you had bought only part of ${rest.length === 1 ? 'is' : 'are'} back with what is still needed (${rest.join(', ')})`,
    )
  if (summary.added.length > 0)
    parts.push(
      `${items(summary.added.length)} newly needed ${summary.added.length === 1 ? 'was' : 'were'} added and marked new (${summary.added.join(', ')})`,
    )
  if (parts.length === 0) return 'Grocery list updated. Nothing on it needed to change.'
  const sentence = parts.join('; ')
  return `Grocery list updated: ${sentence.charAt(0).toLowerCase()}${sentence.slice(1)}.`.replace(
    'updated: ',
    'updated: ',
  )
}

/** planListSignature, shortened to something small enough to keep beside the plan (FNV-1a, 32 bits). */
export function planListHash(plan: MealPlanResult): string {
  let hash = 0x811c9dc5
  for (const char of planListSignature(plan)) {
    hash ^= char.codePointAt(0) ?? 0
    hash = Math.imul(hash, 0x01000193) >>> 0
  }
  return hash.toString(16).padStart(8, '0')
}

/**
 * Where an active list without a plan came from, by what is on it: a line is the user's own when they typed it in and
 * no recipe asked for it (manual, with nothing in needed_for); every other line was put there for a recipe. So a list
 * of hand-added lines is not "made by a recommendation".
 */
function describeOrigin(sections: GroceryList['sections']): string {
  const items = sections.flatMap((s) => s.items)
  const own = items.filter((i) => i.manual && i.needed_for.length === 0).length
  const fromRecipes = items.length - own
  if (own === 0) return 'made by a recommendation'
  if (fromRecipes === 0) return 'which you wrote by hand'
  return `from a recommendation, plus ${own} line${own === 1 ? '' : 's'} you added by hand`
}

/** True when the list holds lines the user typed in by hand, which a plan's list never removes (carry_forward). */
export function hasHandAddedLines(list: GroceryList): boolean {
  return shoppableSections(list.sections).some((s) =>
    s.items.some((i) => i.manual && i.needed_for.length === 0),
  )
}

/** What the replace prompt says is already on the Grocery list, in a sentence. */
export function describeActiveList(list: GroceryList): string {
  const sections = shoppableSections(list.sections)
  const items = sections.reduce((n, s) => n + s.items.length, 0)
  const ticked = sections.reduce((n, s) => n + s.items.filter((i) => i.checked).length, 0)
  const lines = `${items} item${items === 1 ? '' : 's'}${ticked > 0 ? `, ${ticked} ticked off` : ''}`
  if (!list.plan) return `the current Grocery list, ${describeOrigin(sections)} (${lines})`
  const shown = list.plan.recipes.slice(0, 3).join(', ')
  const more = list.plan.recipes.length - 3
  const recipes = more > 0 ? `${shown} and ${more} more` : shown
  return `the active plan, ${formatDay(list.plan.start_date)} to ${formatDay(list.plan.end_date)} (${list.plan.day_count} day${list.plan.day_count === 1 ? '' : 's'}${recipes ? `: ${recipes}` : ''}), with a shopping list of ${lines}`
}
