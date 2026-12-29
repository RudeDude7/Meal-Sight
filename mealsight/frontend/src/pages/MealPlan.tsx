import { useCallback, useEffect, useRef, useState } from 'react'

import { ApiError } from '@/api/client'
import { getGroceryList, putPlanGroceryList } from '@/api/grocery'
import { createMealPlan, getPlanOptions } from '@/api/mealPlan'
import { AfterCookNotice } from '@/components/mealplan/AfterCookNotice'
import { PlanConfirmBar, type ActivePlanSummary } from '@/components/mealplan/PlanConfirmBar'
import { PlanDayCard } from '@/components/mealplan/PlanDayCard'
import { PlanExportBar } from '@/components/mealplan/PlanExportBar'
import { PlanReadiness } from '@/components/mealplan/PlanReadiness'
import { WeeklyNutrition } from '@/components/mealplan/WeeklyNutrition'
import { PlanShoppingList } from '@/components/mealplan/PlanShoppingList'
import { SharedIngredients } from '@/components/mealplan/SharedIngredients'
import { PlanSettingsForm } from '@/components/mealplan/PlanSettingsForm'
import { Button } from '@/components/primitives/Button'
import { EmptyState } from '@/components/primitives/EmptyState'
import { RecipeIcon } from '@/components/primitives/RecipeIcon'
import { Stamp } from '@/components/primitives/Stamp'
import { Ticket } from '@/components/primitives/Ticket'
import { useBrowserProfile } from '@/lib/browserProfileContext'
import { addDays, daysBetween, formatDay, todayIn } from '@/lib/planDates'
import {
  affectedDays,
  clearStoredPlan,
  cookableOnlySpecs,
  describeActiveList,
  hasHandAddedLines,
  leftoverChoice,
  leftoverSpecs,
  moveLeftoverSpecs,
  loadSeenRecipes,
  markCooked,
  planDrift,
  planEndDate,
  planIsPast,
  planSlotKey,
  planListHash,
  planRecipeNames,
  loadStoredPlan,
  lockableIndices,
  recipesAt,
  refreshSpecs,
  regenerateSpecs,
  rerollSummary,
  rolledPastAfter,
  rememberPlan,
  removeSpecs,
  specsFor,
  swapSpecs,
  type AffectedDay,
  type ConfirmedInfo,
  type CookedRecord,
  type PlanDrift,
  type PlanSlot,
} from '@/lib/planState'
import {
  applyRelaxation,
  resetToProfile,
  settingsError,
  settingsFromProfile,
  toRequest,
  type PlanSettings,
} from '@/lib/planSettings'
import { describeLoss, lossSentence, readSlot, saveGuarded, type Known } from '@/lib/planSync'
import { clientTimezone } from '@/lib/timezone'
import { isObject, readJson, writeJson } from '@/lib/persist'
import type { CookResponse } from '@/types/cook'
import type { MealPlanResult, PlanDaySpec, PlanOption, Relaxation } from '@/types/mealPlan'
import type { GroceryList, ReconcileSummary } from '@/types/pantry'

function useElapsedSeconds(startedAt: number | null): number {
  const [elapsed, setElapsed] = useState(0)

  useEffect(() => {
    if (startedAt === null) return
    setElapsed((Date.now() - startedAt) / 1000)
    // Same 100ms tick as recommend/LoadingView.tsx's own timer — fine
    // enough to visibly move every frame, cheap enough to cost nothing
    // over a real multi-second planning run.
    const interval = setInterval(() => setElapsed((Date.now() - startedAt) / 1000), 100)
    return () => clearInterval(interval)
  }, [startedAt])

  return elapsed
}

/**
 * Planning evaluates many more candidates than a single recommendation
 * (match_ingredients called once per candidate in the pool, not once
 * per short list — see mealsight.agent.meal_planner's own module
 * docstring). No message stream exists for this synchronous POST
 * (unlike /api/recommend's own WebSocket), so this reuses only the
 * live-timer half of recommend/LoadingView.tsx's own pattern.
 */
function PlanningLoadingView({ startedAt }: { startedAt: number }) {
  const elapsedSeconds = useElapsedSeconds(startedAt)
  return (
    <div className="flex flex-col items-center gap-6 rounded-sm border border-ink-900 bg-paper-raised p-8">
      <RecipeIcon category="loading" animated size="large" />
      <div className="font-mono text-title tabular-nums text-signal-active" aria-live="polite">
        {elapsedSeconds.toFixed(1)}s
      </div>
      <p className="text-body-lg text-ink-600">
        Evaluating candidate recipes across the week — this takes longer than a single
        recommendation.
      </p>
    </div>
  )
}

const SETTINGS_DRAFT_KEY = 'mealsight.plansettings.v1'

type Action =
  { kind: 'swap' | 'remove' | 'add-back' | 'pick'; index: number } | { kind: 'regenerate' }

const newPlanId = (): string =>
  typeof crypto !== 'undefined' && 'randomUUID' in crypto
    ? crypto.randomUUID()
    : `plan-${Date.now()}-${Math.random().toString(16).slice(2)}`

const summaryOf = (stored: { plan: MealPlanResult } | null): ActivePlanSummary | null =>
  stored
    ? {
        startDate: stored.plan.start_date,
        endDate: planEndDate(stored.plan),
        days: stored.plan.days.length,
        recipes: planRecipeNames(stored.plan),
      }
    : null

const tickedNames = (list: GroceryList | null): string[] =>
  list ? list.sections.flatMap((sec) => sec.items.filter((i) => i.checked).map((i) => i.name)) : []

/**
 * A plan the user works with, not a one-shot result. Lock the days you like, swap one for another recipe, remove
 * one you are eating out, or re-roll everything unlocked; the server plans the open days around the rest. Dates
 * are real ("Mon Dec 15") and come from the server, which derives day i as start date + i. The plan, its locks
 * and its settings are kept in this browser (localStorage) so a reload gives it back, and on the way back it is
 * re-evaluated against the pantry as it is now.
 */
export function MealPlan() {
  const { profile } = useBrowserProfile()
  const timezone = clientTimezone()
  const today = todayIn(timezone)

  // The stored plan is read once. When there is none, the form opens pre-filled from the profile.
  // Two slots: a draft being worked on, and the one confirmed plan. The draft is shown when there is one.
  const [initialDraft] = useState(() => loadStoredPlan('draft'))
  const [initialActive] = useState(() => loadStoredPlan('active'))
  // What each slot held when this tab last read or wrote it: a write is refused if the slot has since changed, so a
  // tab left open cannot write its old picture of the plan over what another tab did (lib/planSync).
  const [initialKnown] = useState<Record<PlanSlot, Known>>(() => ({
    draft: readSlot('draft'),
    active: readSlot('active'),
  }))
  const known = useRef(initialKnown)
  const initial = initialDraft ?? initialActive
  const [confirmed, setConfirmed] = useState<ConfirmedInfo | null>(() =>
    initialDraft ? null : (initialActive?.confirmed ?? null),
  )
  // A confirmed plan kept beside the draft on screen, so confirming the draft can say what it replaces.
  const [otherActive, setOtherActive] = useState<ActivePlanSummary | null>(() =>
    initialDraft ? summaryOf(initialActive) : null,
  )
  const [serverList, setServerList] = useState<GroceryList | null>(null)
  const [confirming, setConfirming] = useState(false)
  const [replacePrompt, setReplacePrompt] = useState<{
    what: string
    keepsHandAdded: boolean
  } | null>(null)
  const [listProblem, setListProblem] = useState<{
    text: string
    action: string
    retry: 'push' | 'restore'
  } | null>(null)
  // What the Grocery page was last sent, as a fingerprint of the plan's list. The plan on screen can differ from it:
  // that is a pending change, offered to the user and never sent behind their back. A plan confirmed before this
  // was kept is read as in step.
  const [syncedHash, setSyncedHash] = useState<string | null>(() =>
    initial && !initialDraft && initialActive?.confirmed
      ? (initialActive.confirmed.syncedHash ?? planListHash(initial.plan))
      : null,
  )
  // A confirmed plan reads as settled; "Edit plan" brings the controls back until the user is done.
  const [editing, setEditing] = useState(false)
  // What the last update of the Grocery list did to it, shown until the plan changes again.
  const [lastUpdate, setLastUpdate] = useState<ReconcileSummary | null>(null)
  // The form is kept as it is edited, plan or no plan, so leaving the page mid-edit loses nothing. A start date
  // already gone by is moved to today rather than planning a week that has passed.
  const [settings, setSettings] = useState<PlanSettings>(() => {
    // A plan that is over opens its date field (a new plan is the only thing left to make): its date must not be
    // a day gone by.
    if (initial)
      return planIsPast(initial.plan, today) && initial.settings.startDate < today
        ? { ...initial.settings, startDate: today }
        : initial.settings
    const kept = readJson(SETTINGS_DRAFT_KEY, 'local', (v) =>
      isObject(v) && typeof v.startDate === 'string' ? (v as unknown as PlanSettings) : null,
    )
    return kept
      ? { ...kept, startDate: kept.startDate < today ? today : kept.startDate }
      : settingsFromProfile(profile, today)
  })
  useEffect(() => {
    writeJson(SETTINGS_DRAFT_KEY, settings, 'local')
  }, [settings])
  const [plan, setPlan] = useState<MealPlanResult | null>(initial?.plan ?? null)
  const [locks, setLocks] = useState<number[]>(initial?.locks ?? [])
  const [cooked, setCooked] = useState<Record<string, CookedRecord>>(initial?.cooked ?? {})
  const [checked, setChecked] = useState<string[]>(initial?.checked ?? [])
  const [checking, setChecking] = useState(false)
  // Another tab changed, replaced or removed the plan on screen: edits wait until this tab is told, and asks, what to show.
  const [conflict, setConflict] = useState<{ slot: PlanSlot; theirs: Known } | null>(null)
  // Recipes this plan's re-rolls have shown and moved away from: excluded from every later re-roll, so it never
  // hands one back. Kept with the plan (a reload does not restart the cycle) and emptied by a new plan.
  const [rolledPast, setRolledPast] = useState<string[]>(initial?.rolledPast ?? [])
  // The last re-roll found nothing unseen and started the memory again: said until the next action.
  const [restarted, setRestarted] = useState(false)
  // Days and the start date belong to a running plan, so their fields refuse input; "Start a new plan" opens them
  // for the NEXT plan (this is that state), and "Generate the new plan" or "Keep this plan" closes them again.
  const [creating, setCreating] = useState(false)
  const [afterCook, setAfterCook] = useState<{
    date: string
    affected: AffectedDay[]
    seconds: number
    daysChecked: number
  } | null>(null)
  const [affectedNotes, setAffectedNotes] = useState<Record<number, string>>({})

  const [loading, setLoading] = useState(false)
  const [startedAt, setStartedAt] = useState<number | null>(null)
  const [action, setAction] = useState<Action | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [relaxations, setRelaxations] = useState<Relaxation[]>([])
  const [dayErrors, setDayErrors] = useState<Record<number, string>>({})
  const [drift, setDrift] = useState<{ fresh: MealPlanResult; drift: PlanDrift } | null>(null)
  // The stored plan could not be re-checked because a service was unreachable: said, never silently skipped.
  const [recheckProblem, setRecheckProblem] = useState<string | null>(null)

  const busy = loading || action !== null || checking || conflict !== null
  const isPast = plan !== null && planIsPast(plan, today)
  // Days and the start date are the plan's while it is running; once it is over, or while a new one is being made,
  // they are the next plan's.
  const fieldsOpen = creating || isPast
  // What a NEW plan is made with when the fields are closed: the values they show (the plan's), never a stale form.
  const newPlanStart = plan !== null && !fieldsOpen ? plan.start_date : undefined
  const newPlanDays = plan !== null && !fieldsOpen ? plan.days.length : undefined
  const status = confirmed ? (isPast ? 'past' : 'confirmed') : 'draft'
  // A confirmed plan that is over is kept to look at, not changed.
  const frozen = confirmed !== null && isPast
  // A confirmed plan reads as settled unless the user is editing it (a past one never is).
  const settled = confirmed !== null && (!editing || frozen)

  // Keep the plan across reloads: a draft in its slot, the confirmed plan in its own.
  useEffect(() => {
    if (!plan || conflict) return
    const stored = {
      savedAt: new Date().toISOString(),
      settings,
      plan,
      locks,
      cooked,
      checked,
      rolledPast,
    }
    const slot: PlanSlot = confirmed ? 'active' : 'draft'
    const next = confirmed
      ? { ...stored, confirmed: { ...confirmed, ...(syncedHash ? { syncedHash } : {}) } }
      : stored
    // A write that would change nothing is not made (opening a second tab is not an edit), and one that would
    // overwrite what another tab did is refused: the banner says so and asks.
    const result = saveGuarded(slot, next, known.current[slot])
    if (result.kind === 'conflict') setConflict({ slot, theirs: result.current })
    else known.current[slot] = result.known
  }, [plan, settings, locks, cooked, checked, confirmed, syncedHash, rolledPast, conflict])

  // Another tab (or the Grocery page) changed the plan this tab shows: say so now, before anything is done on a
  // stale picture. The slot this tab is not showing is only kept up with.
  const shownSlot: PlanSlot = confirmed ? 'active' : 'draft'
  const shown = useRef({ slot: shownSlot, hasPlan: plan !== null })
  shown.current = { slot: shownSlot, hasPlan: plan !== null }
  useEffect(() => {
    function onStorage(event: StorageEvent): void {
      const slots: PlanSlot[] =
        event.key === null
          ? ['draft', 'active']
          : event.key === planSlotKey('draft')
            ? ['draft']
            : event.key === planSlotKey('active')
              ? ['active']
              : []
      for (const slot of slots) {
        const now = readSlot(slot)
        if (slot !== shown.current.slot || !shown.current.hasPlan) known.current[slot] = now
        else if (now.content !== known.current[slot].content) setConflict({ slot, theirs: now })
      }
    }
    window.addEventListener('storage', onStorage)
    return () => window.removeEventListener('storage', onStorage)
  }, [])

  // On the way back from a reload: re-evaluate the stored plan against the pantry and recipes as they are now.
  const refreshed = useRef(false)
  useEffect(() => {
    if (refreshed.current || !initial) return
    refreshed.current = true
    const stored = initial.plan
    createMealPlan(
      toRequest(initial.settings, {
        daySpecs: refreshSpecs(stored),
        days: stored.days.length,
        startDate: stored.start_date,
      }),
    )
      .then((fresh) => {
        const found = planDrift(stored, fresh)
        if (found.removedRecipes.length > 0) {
          // A recipe that no longer exists is shown as such straight away: the stored copy is simply wrong.
          setPlan(fresh)
        } else if (found.pantryChanged) {
          setDrift({ fresh, drift: found })
        }
      })
      .catch((err: unknown) => {
        // The stored plan still shows. If the cause is a service that could not be reached, say so: the plan
        // may be out of date and it has NOT been checked, which is different from "checked and fine".
        if (err instanceof ApiError && err.code === 'service_unavailable') {
          setRecheckProblem(
            `${err.message} This plan is shown as it was last saved and could not be checked against your pantry and the recipes.`,
          )
        }
      })
  }, [initial])

  const request = useCallback(
    (
      daySpecs: PlanDaySpec[] | undefined,
      exclude: string[] | undefined,
      count: number,
      allowPartial = true,
      newPlanStartDate?: string,
    ) =>
      createMealPlan({
        // Re-planning (day specs given) keeps the plan's own start date; the form's is for a new plan.
        ...toRequest(settings, {
          daySpecs,
          exclude,
          days: count,
          startDate: daySpecs ? plan?.start_date : newPlanStartDate,
        }),
        allow_partial: allowPartial,
        pinned_days: locks,
        recently_planned: loadSeenRecipes(),
        timezone,
      }),
    [settings, timezone, locks, plan?.start_date],
  )

  async function handleGenerate(using: PlanSettings = settings): Promise<void> {
    const problem = settingsError(using)
    if (problem) {
      setError(problem)
      return
    }
    setLoading(true)
    setError(null)
    setRelaxations([])
    setDayErrors({})
    setDrift(null)
    setStartedAt(Date.now())
    try {
      const result =
        using === settings
          ? await request(
              undefined,
              undefined,
              newPlanDays ?? Number(settings.days),
              true,
              newPlanStart,
            )
          : await createMealPlan({
              ...toRequest(using, {
                days: newPlanDays ?? Number(using.days),
                startDate: newPlanStart,
              }),
              recently_planned: loadSeenRecipes(),
              timezone,
            })
      if (confirmed) {
        // The confirmed plan is untouched in its own slot; this new plan is a draft beside it.
        setOtherActive(summaryOf(loadStoredPlan('active')))
        setConfirmed(null)
        setEditing(false)
        setServerList(null)
        setListProblem(null)
      }
      setReplacePrompt(null)
      setCreating(false)
      setRolledPast([])
      setRestarted(false)
      setPlan(result)
      rememberPlan(result, today)
      setLocks([])
      setCooked({})
      setChecked([])
      setAfterCook(null)
      setAffectedNotes({})
    } catch (err) {
      setRelaxations(err instanceof ApiError ? err.relaxations : [])
      setError(
        err instanceof ApiError && err.code === 'plan_unsatisfiable'
          ? `Couldn't build a plan with these constraints: ${err.message}${
              err.relaxations.length === 0
                ? ' Nothing short of a different request would fill it.'
                : ''
            }`
          : err instanceof ApiError
            ? err.message
            : 'Could not generate a meal plan.',
      )
    } finally {
      setLoading(false)
    }
  }

  /**
   * The ONE way a plan on screen changes. Every mutation (a swap, a pick, a re-roll, a removal, a day added back,
   * leftovers, "plan only the days I can cook", a cook) asks the server to evaluate the plan's days and adopts its
   * whole answer here. Nothing derived from the recipe set (the shopping list, what is shared between days, the
   * weekly nutrition, how much the pantry can cook) is ever edited or carried over locally, so none of it can be
   * left describing the plan as it was. `released` days stop being locked; `lock` pins a day the user chose.
   */
  function adopt(
    result: MealPlanResult,
    change: { released?: number[]; lock?: number } = {},
  ): void {
    const lockable = new Set(lockableIndices(result))
    setPlan(result)
    setAffectedNotes({})
    setLocks((current) => {
      const kept = current.filter((i) => lockable.has(i) && !(change.released ?? []).includes(i))
      return change.lock !== undefined && !kept.includes(change.lock)
        ? [...kept, change.lock]
        : kept
    })
  }

  /**
   * Re-plans with some days settled. On failure the plan on screen is left exactly as it was.
   *
   * `rolling` is set by a re-roll: the recipes on the days being replaced. They join what earlier re-rolls moved away
   * from, and all of it is excluded, so a re-roll never returns a plan already seen. If that leaves nothing the
   * server can fill the days with, it tries once more excluding only what is being replaced, and says so: the
   * cycle starts again, and some recipes may repeat. Only a re-roll that worked adds to the memory.
   */
  async function replan(
    next: Action,
    specs: PlanDaySpec[],
    exclude: string[],
    rolling?: string[],
  ): Promise<void> {
    if (!plan) return
    const problem = settingsError(settings)
    if (problem) {
      setError(problem)
      return
    }
    setAction(next)
    setError(null)
    setDayErrors({})
    setDrift(null)
    setAfterCook(null)
    setRestarted(false)
    try {
      // A swap or re-roll that cannot be done fails and leaves the plan alone: it must not punch a hole in it.
      let result: MealPlanResult
      let startedAgain = false
      if (rolling) {
        try {
          result = await request(
            specs,
            [...new Set([...rolledPast, ...rolling])],
            plan.days.length,
            false,
          )
        } catch (err) {
          if (!(
            err instanceof ApiError &&
            err.code === 'plan_unsatisfiable' &&
            rolledPast.length > 0
          ))
            throw err
          startedAgain = true
          result = await request(specs, rolling, plan.days.length, false)
        }
        setRolledPast(rolledPastAfter(rolledPast, rolling, startedAgain))
        setRestarted(startedAgain)
      } else result = await request(specs, exclude, plan.days.length, false)
      // A recipe the user chose by hand is locked, so a later re-roll does not undo the choice.
      adopt(result, {
        released: next.kind === 'regenerate' || next.kind === 'pick' ? [] : [next.index],
        lock: next.kind === 'pick' ? next.index : undefined,
      })
    } catch (err) {
      if (err instanceof ApiError && err.code === 'plan_unsatisfiable') {
        const index = next.kind === 'regenerate' ? err.dayIndex : next.index
        const day = index === null ? undefined : plan.days[index]
        const when = day ? formatDay(day.date) : 'that day'
        const message =
          next.kind === 'regenerate'
            ? `No other combination fits ${when} with the current pantry and settings. The plan is unchanged.`
            : `No other recipe fits ${when} with the current pantry and settings. The plan is unchanged.`
        if (next.kind === 'regenerate') setError(message)
        else setDayErrors({ [next.index]: message })
      } else {
        setError(err instanceof ApiError ? err.message : 'Could not update the plan.')
      }
    } finally {
      setAction(null)
    }
  }

  /**
   * A planned day was cooked through the existing /api/cook. The day shows as cooked at once; then the whole plan is
   * evaluated again, with every recipe kept, against the pantry as the cook left it, and that answer is adopted like
   * any other (so the shopping list, readiness and nutrition no longer count the cooked day). The user is told which
   * later days it changed. No recipe is ever swapped for them: re-planning those days is offered, not done.
   */
  async function handleCooked(
    index: number,
    response: CookResponse,
    rating: number | null,
  ): Promise<void> {
    if (!plan) return
    const marked = markCooked(plan, index, response.meal.servings_made ?? undefined)
    const cookedDate = plan.days[index]?.date ?? ''
    setPlan(marked)
    setLocks((current) => current.filter((i) => i !== index))
    setCooked((current) => ({
      ...current,
      [String(index)]: {
        meal_id: response.meal.id,
        cooked_at: new Date().toISOString(),
        // A repeat of a cook already logged: the rating and receipt it carries are the first cook's, not this one's.
        rating: response.idempotent_replay ? response.meal.rating : rating,
        // The first cook's lines are kept on a replay only to name what to look up in the pantry; the card never
        // shows them as a change that just happened.
        receipt: { deducted: response.deducted, skipped: response.skipped },
        ...(response.idempotent_replay ? { replayed: true } : {}),
      },
    }))
    setAfterCook(null)
    setError(null)
    setChecking(true)
    const started = performance.now()
    try {
      const fresh = await request(specsFor(marked), undefined, marked.days.length)
      const affected = affectedDays(marked, fresh, index, locks)
      const later = marked.days.filter((d) => d.state === 'planned' && d.day_index > index).length
      adopt(fresh)
      setAfterCook({
        date: cookedDate,
        affected,
        seconds: (performance.now() - started) / 1000,
        daysChecked: later,
      })
      setAffectedNotes(
        Object.fromEntries(
          affected.map((day) => [
            day.index,
            day.newlyMissing.length > 0
              ? `Cooking ${formatDay(cookedDate)} used up ${day.newlyMissing.join(', ')}, so you now need to buy ${day.newlyMissing.length === 1 ? 'it' : 'them'} for this day.`
              : `Cooking ${formatDay(cookedDate)} means this day can no longer be cooked from your pantry.`,
          ]),
        ),
      )
    } catch {
      setError(
        'That meal was logged and your pantry updated, but the plan could not be re-checked just now, so its shopping list and later days may be out of date.',
      )
    } finally {
      setChecking(false)
    }
  }

  const replanAffected = (): void => {
    if (!plan || !afterCook) return
    const open = afterCook.affected.filter((d) => !d.locked).map((d) => d.index)
    if (open.length === 0) return
    void replan({ kind: 'regenerate' }, specsFor(plan, { open }), [], recipesAt(plan, open))
  }

  const toggleChecked = (name: string): void => {
    if (conflict !== null) return // a tick made on a stale picture would only be thrown away
    setChecked((current) =>
      current.includes(name) ? current.filter((n) => n !== name) : [...current, name],
    )
  }

  const toggleLock = (index: number): void =>
    setLocks((current) =>
      current.includes(index) ? current.filter((i) => i !== index) : [...current, index],
    )

  /** Every recipe eligible for one day: the plan's settings hold and the recipe is not already in the plan. */
  const loadOptions = () => {
    const inPlan = (plan?.days ?? []).flatMap((d) =>
      'recipe_id' in d && d.recipe_id ? [d.recipe_id] : [],
    )
    const { dietary_restrictions, max_cook_time_minutes, avoid_ingredients, disliked_ingredients } =
      toRequest(settings)
    return getPlanOptions({
      dietary_restrictions,
      max_cook_time_minutes,
      avoid_ingredients,
      disliked_ingredients,
      exclude_recipe_ids: inPlan,
    })
  }
  /** The user chose a recipe for a day: it replaces that day's, every other day stays, and the day is locked. */
  const pickRecipe = (index: number, option: PlanOption): void => {
    if (!plan) return
    const specs = specsFor(plan)
    specs[index] = { state: 'locked', recipe_id: option.recipe_id, recipe_name: option.name }
    void replan({ kind: 'pick', index }, specs, [])
  }

  // ---- confirming ----

  /** Sends the plan's shopping list to the Grocery page's list (the same plan id updates it in place). */
  const pushList = useCallback(
    async (current: MealPlanResult, planId: string, ticked: string[] = []): Promise<boolean> => {
      try {
        const saved = await putPlanGroceryList({
          plan_id: planId,
          start_date: current.start_date,
          end_date: planEndDate(current),
          day_count: current.days.length,
          recipes: planRecipeNames(current),
          sections: current.grocery_list?.sections ?? [],
          checked_names: ticked,
          unresolved_days: current.days.filter((d) => d.state === 'unavailable').length,
          evaluated_at: current.evaluated_at ?? null,
        })
        setSyncedHash(planListHash(current))
        setServerList(saved)
        setLastUpdate(saved.reconcile ?? null)
        setListProblem(null)
        return true
      } catch (err) {
        setListProblem({
          text: `The Grocery list could not be updated${err instanceof ApiError ? `: ${err.message}` : '.'}`,
          action: 'Try again',
          retry: 'push',
        })
        return false
      }
    },
    [],
  )

  const doConfirm = async (): Promise<void> => {
    if (!plan) return
    setConfirming(true)
    setReplacePrompt(null)
    const planId = newPlanId()
    const ok = await pushList(plan, planId, checked)
    setConfirming(false)
    if (!ok) return
    setConfirmed({ planId, confirmedAt: new Date().toISOString() })
    clearStoredPlan('draft')
    known.current.draft = readSlot('draft')
    setOtherActive(null)
    setChecked([])
  }

  /** Confirm: asks first when the Grocery list already holds something, and says what. */
  const startConfirm = async (): Promise<void> => {
    if (!plan) return
    setConfirming(true)
    setListProblem(null)
    try {
      let existing: GroceryList | null = null
      try {
        existing = await getGroceryList()
      } catch (err) {
        if (!(err instanceof ApiError && err.status === 404)) throw err
      }
      const holdsSomething =
        existing !== null && (existing.plan != null || existing.sections.length > 0)
      if (existing && holdsSomething) {
        setReplacePrompt({
          what: describeActiveList(existing),
          keepsHandAdded: hasHandAddedLines(existing),
        })
        setConfirming(false)
        return
      }
    } catch (err) {
      setConfirming(false)
      setListProblem({
        text: `Could not check the Grocery list${err instanceof ApiError ? `: ${err.message}` : '.'}`,
        action: 'Try again',
        retry: 'push',
      })
      return
    }
    setConfirming(false)
    await doConfirm()
  }

  /**
   * The user asked to see what another tab did: the page takes what storage holds now (the draft when there is one,
   * as on a reload), and everything this tab had done since it last agreed with storage is dropped, as the banner said.
   */
  const showCurrentPlan = (): void => {
    const draft = loadStoredPlan('draft')
    const active = loadStoredPlan('active')
    const next = draft ?? active
    known.current = { draft: readSlot('draft'), active: readSlot('active') }
    setConflict(null)
    setRestarted(false)
    setDrift(null)
    setAfterCook(null)
    setAffectedNotes({})
    setDayErrors({})
    setError(null)
    setEditing(false)
    setReplacePrompt(null)
    setConfirmed(draft ? null : (active?.confirmed ?? null))
    setOtherActive(draft ? summaryOf(active) : null)
    setSyncedHash(
      next && !draft && active?.confirmed
        ? (active.confirmed.syncedHash ?? planListHash(next.plan))
        : null,
    )
    setPlan(next?.plan ?? null)
    if (next) setSettings(next.settings)
    setLocks(next?.locks ?? [])
    setCooked(next?.cooked ?? {})
    setChecked(next?.checked ?? [])
    setRolledPast(next?.rolledPast ?? [])
  }

  /** Back from a draft to the confirmed plan beside it (the draft is dropped). */
  const backToActive = (): void => {
    const stored = loadStoredPlan('active')
    if (!stored) return
    clearStoredPlan('draft')
    known.current.draft = readSlot('draft')
    setSettings(stored.settings)
    setPlan(stored.plan)
    setLocks(stored.locks)
    setCooked(stored.cooked)
    setChecked(stored.checked)
    setRolledPast(stored.rolledPast ?? [])
    setRestarted(false)
    setConfirmed(stored.confirmed ?? null)
    setSyncedHash(stored.confirmed?.syncedHash ?? planListHash(stored.plan))
    setEditing(false)
    setOtherActive(null)
    setReplacePrompt(null)
    setDrift(null)
    setAfterCook(null)
    setAffectedNotes({})
  }

  // A confirmed plan's edits are pending until the user sends them: the Grocery list is theirs, so it is updated when
  // they say so (the banner), not on every change. What is sent is exactly what was sent automatically before.
  const listPending =
    confirmed !== null && plan !== null && !frozen && syncedHash !== planListHash(plan)

  // Whether the Grocery list is still this plan's (another visitor may have confirmed theirs), and its ticks.
  useEffect(() => {
    if (!confirmed) return
    let live = true
    getGroceryList()
      .then((list) => {
        if (!live) return
        setServerList(list)
        if (list.plan?.plan_id !== confirmed.planId && !frozen) {
          setListProblem({
            text: 'The Grocery list is no longer this plan’s: another plan or a recommendation replaced it.',
            action: 'Put this plan’s list back',
            retry: 'restore',
          })
        }
      })
      .catch(() => live && setServerList(null))
    return () => {
      live = false
    }
  }, [confirmed, frozen])

  const retryList = (): void => {
    if (!plan || !listProblem) return
    if (!confirmed) void startConfirm()
    else void pushList(plan, confirmed.planId)
  }
  const removeDay = (index: number): void => {
    if (!plan) return
    void replan({ kind: 'remove', index }, removeSpecs(plan, index), [])
  }
  const addBackDay = (index: number): void => {
    if (!plan) return
    void replan({ kind: 'add-back', index }, swapSpecs(plan, index), [])
  }
  /** Change one setting the server found would fill the missing days, and plan again from scratch. */
  const relax = (relaxation: Relaxation): void => {
    const next = applyRelaxation(settings, relaxation)
    setSettings(next)
    void handleGenerate(next)
  }
  /** Keep only the days that can be cooked now: the others become days off (the existing day-off state). */
  const cookableOnly = (keepLocked: number[] = []): void => {
    if (!plan) return
    void replan({ kind: 'regenerate' }, cookableOnlySpecs(plan, keepLocked), [])
  }
  /** "Start a new plan": opens Days and the start date for the new plan, from what the running plan has. */
  const startNew = (): void => {
    if (!plan) return
    setSettings((current) => ({
      ...current,
      days: String(plan.days.length),
      startDate: plan.start_date < today ? today : plan.start_date,
    }))
    setCreating(true)
  }
  /** Back out of making a new plan: the fields close on the running plan's own values. */
  const cancelNew = (): void => {
    if (!plan) return
    setSettings((current) => ({
      ...current,
      days: String(plan.days.length),
      startDate: plan.start_date,
    }))
    setCreating(false)
  }
  /** "Cook once, eat twice": the day the user chose becomes leftovers of this one. The server does the rest. */
  const addLeftoverDay = (index: number, target: number): void => {
    if (!plan) return
    void replan({ kind: 'regenerate' }, leftoverSpecs(plan, index, target), [])
  }
  /** "Move these leftovers": the leftover day `index` becomes a cook day again and `target` eats them instead. */
  const moveLeftoverDay = (index: number, target: number): void => {
    if (!plan) return
    void replan({ kind: 'regenerate' }, moveLeftoverSpecs(plan, index, target), [])
  }
  const regenerate = (): void => {
    if (!plan) return
    const specs = regenerateSpecs(plan, locks)
    const open = specs.flatMap((s, i) => (s.state === 'open' ? [i] : []))
    void replan({ kind: 'regenerate' }, specs, [], recipesAt(plan, open))
  }

  const reroll = plan ? rerollSummary(plan, locks) : null
  const leftoverFor = (day: MealPlanResult['days'][number]) =>
    day.state === 'planned'
      ? leftoverChoice(day.leftover_options, day.leftover_reason, locks)
      : { options: [], reason: null }
  const moveFor = (day: MealPlanResult['days'][number]) =>
    day.state === 'leftover'
      ? leftoverChoice(day.move_options, day.move_reason, locks)
      : { options: [], reason: null }
  const last = plan ? addDays(plan.start_date, plan.days.length - 1) : ''

  return (
    <section className="rounded-sm bg-paper-raised p-8">
      <h1 className="text-title text-ink-900">Meal Plan</h1>
      <p className="mt-2 text-body-lg text-ink-600">
        A day-by-day plan that uses your pantry and what's expiring first, and buys as little as it
        can. Lock days you like; swap or remove the rest.
      </p>

      <div className="mt-6 print:hidden">
        <PlanSettingsForm
          settings={settings}
          onChange={setSettings}
          profile={profile}
          onResetToProfile={() => setSettings((current) => resetToProfile(current, profile))}
          onGenerate={() => void handleGenerate()}
          relaxations={relaxations}
          onRelax={relax}
          disabled={busy}
          hasPlan={plan !== null}
          error={error}
          planStartDate={plan?.start_date ?? null}
          planDays={plan?.days.length ?? null}
          fieldsOpen={fieldsOpen}
          creating={creating}
          onStartNew={startNew}
          onCancelNew={cancelNew}
        />
      </div>

      <div className="mt-6">
        {loading && startedAt !== null && <PlanningLoadingView startedAt={startedAt} />}

        {!loading && !plan && (
          <EmptyState
            illustration="list-pad"
            message="Set your days and servings above, then generate a plan."
          />
        )}

        {!loading && plan && (
          <div className="flex flex-col gap-6">
            {conflict && (
              <Ticket padding="compact">
                <div className="flex flex-wrap items-center gap-3" data-testid="plan-conflict">
                  <Stamp signal="info">changed in another tab</Stamp>
                  <div className="flex flex-col gap-1">
                    <p className="text-body-lg text-ink-900">
                      {conflict.theirs.stored === null
                        ? 'This plan was confirmed, replaced or removed in another tab.'
                        : 'This plan was changed in another tab.'}{' '}
                      Nothing is saved from here until you look.
                    </p>
                    <p className="text-label text-ink-600" data-testid="plan-conflict-loss">
                      {lossSentence(
                        describeLoss(known.current[conflict.slot].stored, {
                          plan: plan,
                          locks,
                          checked,
                          cooked,
                        }),
                      )}
                    </p>
                  </div>
                  <Button variant="secondary" onClick={showCurrentPlan}>
                    Show the current plan
                  </Button>
                </div>
              </Ticket>
            )}
            {recheckProblem && (
              <Ticket padding="compact">
                <div className="flex flex-wrap items-center gap-3" data-testid="plan-unreachable">
                  <Stamp signal="negative">service unreachable</Stamp>
                  <p className="text-body-lg text-ink-900">{recheckProblem}</p>
                </div>
              </Ticket>
            )}
            {(plan.service_notices ?? []).length > 0 && (
              <div className="space-y-1" data-testid="service-notices">
                {(plan.service_notices ?? []).map((notice) => (
                  <p key={notice} className="text-label text-signal-info">
                    {notice}
                  </p>
                ))}
              </div>
            )}
            {drift && (
              <Ticket padding="compact">
                <div className="flex flex-wrap items-center gap-3" data-testid="pantry-drift">
                  <Stamp signal="info">plan out of date</Stamp>
                  <p className="text-body-lg text-ink-900">
                    Something this plan depends on has changed since it was made (your pantry, or
                    how its shopping list is written), so what you can cook and what to buy may be
                    out of date.{' '}
                    {drift.drift.buyNow === drift.drift.buyBefore
                      ? 'You would still buy the same number of ingredients.'
                      : `You would now buy ${drift.drift.buyNow} distinct ingredient${drift.drift.buyNow === 1 ? '' : 's'} instead of ${drift.drift.buyBefore}.`}
                    {confirmed !== null &&
                      ' Refreshing changes this plan only; your Grocery list is updated separately.'}
                  </p>
                  <Button
                    variant="secondary"
                    onClick={() => {
                      adopt(drift.fresh)
                      setDrift(null)
                    }}
                  >
                    Refresh this plan
                  </Button>
                  <Button variant="ghost" onClick={() => setDrift(null)}>
                    Keep as it was
                  </Button>
                </div>
              </Ticket>
            )}

            {plan.leftover_notices && plan.leftover_notices.length > 0 && (
              <Ticket padding="compact">
                <ul className="text-body-lg text-ink-900" data-testid="leftover-notices">
                  {plan.leftover_notices.map((note) => (
                    <li key={note}>{note}</li>
                  ))}
                </ul>
              </Ticket>
            )}

            {afterCook && (
              <AfterCookNotice
                list={confirmed === null ? 'draft' : listPending ? 'pending' : 'synced'}
                cookedDate={afterCook.date}
                affected={afterCook.affected}
                seconds={afterCook.seconds}
                daysChecked={afterCook.daysChecked}
                busy={busy}
                onReplan={replanAffected}
                onDismiss={() => setAfterCook(null)}
              />
            )}

            <PlanConfirmBar
              status={status}
              listItems={
                serverList && serverList.plan?.plan_id === confirmed?.planId
                  ? serverList.sections.reduce((n, sec) => n + sec.items.length, 0)
                  : null
              }
              listTicked={tickedNames(serverList).length}
              otherActive={otherActive}
              onBackToActive={backToActive}
              busy={busy}
              confirming={confirming}
              onConfirm={() => void startConfirm()}
              replacePrompt={replacePrompt?.what ?? null}
              keepsHandAdded={replacePrompt?.keepsHandAdded ?? false}
              onReplace={() => void doConfirm()}
              onKeep={() => setReplacePrompt(null)}
              pending={listPending}
              onUpdateList={() => confirmed && void pushList(plan, confirmed.planId)}
              editing={editing}
              onToggleEdit={() => setEditing((on) => !on)}
              lastUpdate={lastUpdate}
              problem={
                listProblem
                  ? { text: listProblem.text, action: listProblem.action, onAction: retryList }
                  : null
              }
            />

            <Ticket padding="compact">
              <p className="text-body-lg text-ink-900" data-testid="plan-range">
                <strong>{formatDay(plan.start_date)}</strong>
                {plan.days.length > 1 && (
                  <>
                    {' '}
                    to <strong>{formatDay(last)}</strong>
                  </>
                )}
                {' — '}
                <strong>{plan.total_distinct_ingredients}</strong> distinct ingredient
                {plan.total_distinct_ingredients === 1 ? '' : 's'} to buy
                {/* One day cannot share anything with another: "0 of those are shared" says nothing. */}
                {plan.days.length > 1 ? (
                  <>
                    , <strong>{plan.shared_ingredient_count}</strong> of those{' '}
                    {plan.shared_ingredient_count === 1 ? 'is' : 'are'} shared across days.
                  </>
                ) : (
                  '.'
                )}
              </p>
              <div className="mt-2 flex flex-wrap items-center gap-3">
                {!settled && (
                  <>
                    <Button
                      variant="secondary"
                      onClick={regenerate}
                      disabled={busy || frozen || (reroll?.rerollable ?? 0) === 0}
                      aria-describedby="reroll-hint"
                    >
                      {action?.kind === 'regenerate' ? 'Re-rolling…' : 'Re-roll unlocked days'}
                    </Button>
                    <span
                      id="reroll-hint"
                      className="text-label text-steel-400 print:hidden"
                      data-testid="reroll-hint"
                    >
                      {reroll?.locked ?? 0} locked, {reroll?.rerollable ?? 0} to re-roll
                      {(reroll?.held ?? 0) > 0
                        ? `, ${reroll?.held} held with ${reroll?.held === 1 ? 'its' : 'their'} leftover ${reroll?.held === 1 ? 'day' : 'days'}`
                        : ''}
                      . Locked days are never touched.
                      {reroll?.reason ? ` ${reroll.reason}` : ''}
                    </span>
                  </>
                )}
              </div>
              {restarted && (
                <p
                  className="mt-2 text-label text-signal-info"
                  role="status"
                  data-testid="reroll-restarted"
                >
                  You&apos;ve now seen every recipe that fits these days. This re-roll starts again,
                  so some may repeat.
                </p>
              )}
            </Ticket>

            <PlanExportBar plan={plan} checked={confirmed ? tickedNames(serverList) : checked} />

            <PlanReadiness
              plan={plan}
              busy={busy}
              onRelax={relax}
              onCookableOnly={cookableOnly}
              locks={locks}
              readOnly={settled}
            />

            <div className="flex flex-col gap-4">
              {plan.days.map((day) => (
                <PlanDayCard
                  key={day.day_index}
                  day={day}
                  locked={locks.includes(day.day_index)}
                  settled={settled}
                  past={daysBetween(today, day.date) < 0}
                  busy={busy || frozen}
                  swapping={
                    action !== null &&
                    action.kind !== 'regenerate' &&
                    action.index === day.day_index
                  }
                  error={dayErrors[day.day_index] ?? null}
                  onToggleLock={() => toggleLock(day.day_index)}
                  loadOptions={loadOptions}
                  onPick={(option) => pickRecipe(day.day_index, option)}
                  onRemove={() => removeDay(day.day_index)}
                  onAddBack={() => addBackDay(day.day_index)}
                  // The server's lists, with the user's locks applied here and now (a lock changes without a request).
                  leftoverOptions={leftoverFor(day).options}
                  onChooseLeftover={(target) => addLeftoverDay(day.day_index, target)}
                  leftoverReason={leftoverFor(day).reason}
                  moveOptions={moveFor(day).options}
                  moveReason={moveFor(day).reason}
                  onMoveLeftover={(target) => moveLeftoverDay(day.day_index, target)}
                  cooked={cooked[String(day.day_index)]}
                  onCooked={(response, rating) =>
                    void handleCooked(day.day_index, response, rating)
                  }
                  affectedNote={affectedNotes[day.day_index]}
                  idempotencyKey={`plan:${plan.start_date}:${day.day_index}:${
                    'recipe_id' in day ? (day.recipe_id ?? 'none') : day.state
                  }`}
                />
              ))}
            </div>

            <WeeklyNutrition summary={plan.nutrition_summary} />

            <SharedIngredients
              shared={plan.shared_ingredients}
              purchasesSaved={plan.purchases_saved}
            />

            {/* A draft has its own checkable list. A confirmed plan's list lives on the Grocery page, so it
                is not shown a second time here: the bar above says how it stands. */}
            <PlanShoppingList
              list={confirmed ? null : plan.grocery_list}
              alreadyHave={plan.already_have}
              checked={checked}
              onToggle={toggleChecked}
              hideList={confirmed !== null}
            />
          </div>
        )}
      </div>
    </section>
  )
}
