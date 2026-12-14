import { useCallback, useEffect, useRef, useState } from 'react'

import { ApiError } from '@/api/client'
import { createMealPlan } from '@/api/mealPlan'
import { AfterCookNotice } from '@/components/mealplan/AfterCookNotice'
import { PlanDayCard } from '@/components/mealplan/PlanDayCard'
import { PlanReadiness } from '@/components/mealplan/PlanReadiness'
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
  cookableOnlySpecs,
  loadSeenRecipes,
  markCooked,
  planDrift,
  loadStoredPlan,
  lockableIndices,
  recipesAt,
  refreshSpecs,
  regenerateSpecs,
  rememberPlan,
  removeSpecs,
  saveStoredPlan,
  specsFor,
  swapSpecs,
  type AffectedDay,
  type CookedRecord,
  type PlanDrift,
} from '@/lib/planState'
import {
  applyRelaxation,
  resetToProfile,
  settingsError,
  settingsFromProfile,
  toRequest,
  type PlanSettings,
} from '@/lib/planSettings'
import { clientTimezone } from '@/lib/timezone'
import type { CookResponse } from '@/types/cook'
import type { MealPlanResult, PlanDaySpec, Relaxation } from '@/types/mealPlan'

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

type Action = { kind: 'swap' | 'remove' | 'add-back'; index: number } | { kind: 'regenerate' }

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
  const [initial] = useState(() => loadStoredPlan())
  const [settings, setSettings] = useState<PlanSettings>(
    () => initial?.settings ?? settingsFromProfile(profile, today),
  )
  const [plan, setPlan] = useState<MealPlanResult | null>(initial?.plan ?? null)
  const [locks, setLocks] = useState<number[]>(initial?.locks ?? [])
  const [cooked, setCooked] = useState<Record<string, CookedRecord>>(initial?.cooked ?? {})
  const [checked, setChecked] = useState<string[]>(initial?.checked ?? [])
  const [checking, setChecking] = useState(false)
  const [afterCook, setAfterCook] = useState<{
    date: string
    fresh: MealPlanResult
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

  const busy = loading || action !== null || checking

  // Keep the plan across reloads.
  useEffect(() => {
    if (plan)
      saveStoredPlan({ savedAt: new Date().toISOString(), settings, plan, locks, cooked, checked })
  }, [plan, settings, locks, cooked, checked])

  // On the way back from a reload: re-evaluate the stored plan against the pantry and recipes as they are now.
  const refreshed = useRef(false)
  useEffect(() => {
    if (refreshed.current || !initial) return
    refreshed.current = true
    const stored = initial.plan
    createMealPlan(
      toRequest(initial.settings, { daySpecs: refreshSpecs(stored), days: stored.days.length }),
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
      .catch(() => {
        // The check is a courtesy. If it fails (offline, a start date long past) the stored plan still shows.
      })
  }, [initial])

  const request = useCallback(
    (
      daySpecs: PlanDaySpec[] | undefined,
      exclude: string[] | undefined,
      count: number,
      allowPartial = true,
    ) =>
      createMealPlan({
        ...toRequest(settings, { daySpecs, exclude, days: count }),
        allow_partial: allowPartial,
        recently_planned: loadSeenRecipes(),
        timezone,
      }),
    [settings, timezone],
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
          ? await request(undefined, undefined, Number(settings.days))
          : await createMealPlan({
              ...toRequest(using, { days: Number(using.days) }),
              recently_planned: loadSeenRecipes(),
              timezone,
            })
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

  /** Re-plans with some days settled. On failure the plan on screen is left exactly as it was. */
  async function replan(next: Action, specs: PlanDaySpec[], exclude: string[]): Promise<void> {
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
    try {
      // A swap or re-roll that cannot be done fails and leaves the plan alone: it must not punch a hole in it.
      const result = await request(specs, exclude, plan.days.length, false)
      const stillLockable = new Set(lockableIndices(result))
      const released = next.kind === 'regenerate' ? [] : [next.index]
      setPlan(result)
      setAffectedNotes({})
      setLocks((current) => current.filter((i) => stillLockable.has(i) && !released.includes(i)))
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
   * A planned day was cooked through the existing /api/cook. The day becomes a cooked one at once; then the LATER days
   * are re-evaluated against the pantry as the cook left it, and the user is told which ones changed. Nothing else
   * is rearranged: that is offered, not done.
   */
  async function handleCooked(
    index: number,
    response: CookResponse,
    rating: number | null,
  ): Promise<void> {
    if (!plan) return
    const marked = markCooked(plan, index)
    const cookedDate = plan.days[index]?.date ?? ''
    setPlan(marked)
    setLocks((current) => current.filter((i) => i !== index))
    setCooked((current) => ({
      ...current,
      [String(index)]: { meal_id: response.meal.id, cooked_at: new Date().toISOString(), rating },
    }))
    setAfterCook(null)
    setError(null)
    setChecking(true)
    const started = performance.now()
    try {
      const fresh = await request(specsFor(marked), undefined, marked.days.length)
      const affected = affectedDays(marked, fresh, index, locks)
      const later = marked.days.filter((d) => d.state === 'planned' && d.day_index > index).length
      setAfterCook({
        date: cookedDate,
        fresh,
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
        'That meal was logged and your pantry updated, but the later days could not be re-checked just now.',
      )
    } finally {
      setChecking(false)
    }
  }

  const replanAffected = (): void => {
    if (!plan || !afterCook) return
    const open = afterCook.affected.filter((d) => !d.locked).map((d) => d.index)
    if (open.length === 0) return
    void replan({ kind: 'regenerate' }, specsFor(plan, { open }), recipesAt(plan, open))
  }

  const toggleChecked = (name: string): void =>
    setChecked((current) =>
      current.includes(name) ? current.filter((n) => n !== name) : [...current, name],
    )

  const toggleLock = (index: number): void =>
    setLocks((current) =>
      current.includes(index) ? current.filter((i) => i !== index) : [...current, index],
    )

  const swapDay = (index: number): void => {
    if (!plan) return
    void replan({ kind: 'swap', index }, swapSpecs(plan, index), recipesAt(plan, [index]))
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
  const cookableOnly = (): void => {
    if (!plan) return
    void replan({ kind: 'regenerate' }, cookableOnlySpecs(plan), [])
  }
  const regenerate = (): void => {
    if (!plan) return
    const specs = regenerateSpecs(plan, locks)
    const open = specs.flatMap((s, i) => (s.state === 'open' ? [i] : []))
    void replan({ kind: 'regenerate' }, specs, recipesAt(plan, open))
  }

  const unlockedCount = plan ? lockableIndices(plan).filter((i) => !locks.includes(i)).length : 0
  const last = plan ? addDays(plan.start_date, plan.days.length - 1) : ''

  return (
    <section className="rounded-sm bg-paper-raised p-8">
      <h1 className="text-title text-ink-900">Meal Plan</h1>
      <p className="mt-2 text-body-lg text-ink-600">
        A day-by-day plan built to reuse what's already in your pantry, use up what's expiring soon,
        and minimize how many new ingredients you have to buy. Lock the days you like, swap or
        remove the ones you don't.
      </p>

      <div className="mt-6">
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
            {drift && (
              <Ticket padding="compact">
                <div className="flex flex-wrap items-center gap-3" data-testid="pantry-drift">
                  <Stamp signal="info">pantry changed</Stamp>
                  <p className="text-body-lg text-ink-900">
                    Your pantry is different from when this plan was made.{' '}
                    {drift.drift.buyNow === drift.drift.buyBefore
                      ? 'You would still buy the same number of ingredients.'
                      : `You would now buy ${drift.drift.buyNow} distinct ingredient${drift.drift.buyNow === 1 ? '' : 's'} instead of ${drift.drift.buyBefore}.`}
                  </p>
                  <Button
                    variant="secondary"
                    onClick={() => {
                      setPlan(drift.fresh)
                      setDrift(null)
                    }}
                  >
                    Update the shopping list
                  </Button>
                  <Button variant="ghost" onClick={() => setDrift(null)}>
                    Keep as it was
                  </Button>
                </div>
              </Ticket>
            )}

            {afterCook && (
              <AfterCookNotice
                cookedDate={afterCook.date}
                affected={afterCook.affected}
                seconds={afterCook.seconds}
                daysChecked={afterCook.daysChecked}
                busy={busy}
                onUpdateList={() => {
                  setPlan(afterCook.fresh)
                  setAfterCook(null)
                  setAffectedNotes({})
                }}
                onReplan={replanAffected}
                onDismiss={() => setAfterCook(null)}
              />
            )}

            <Ticket padding="compact">
              <p className="text-body-lg text-ink-900" data-testid="plan-range">
                <strong>{formatDay(plan.start_date)}</strong> to <strong>{formatDay(last)}</strong>
                {' — '}
                <strong>{plan.total_distinct_ingredients}</strong> distinct ingredient
                {plan.total_distinct_ingredients === 1 ? '' : 's'} to buy,{' '}
                <strong>{plan.shared_ingredient_count}</strong> of those{' '}
                {plan.shared_ingredient_count === 1 ? 'is' : 'are'} shared across more than one day,
                so nothing extra gets bought for them twice.
              </p>
              <div className="mt-2 flex flex-wrap items-center gap-3">
                <Button
                  variant="secondary"
                  onClick={regenerate}
                  disabled={busy || unlockedCount === 0}
                >
                  {action?.kind === 'regenerate' ? 'Re-rolling…' : 'Re-roll unlocked days'}
                </Button>
                <span className="text-label text-steel-400">
                  {locks.length} locked, {unlockedCount} unlocked. Locked days are never touched.
                </span>
              </div>
            </Ticket>

            <PlanReadiness plan={plan} busy={busy} onRelax={relax} onCookableOnly={cookableOnly} />

            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              {plan.days.map((day) => (
                <PlanDayCard
                  key={day.day_index}
                  day={day}
                  locked={locks.includes(day.day_index)}
                  past={daysBetween(today, day.date) < 0}
                  busy={busy}
                  swapping={
                    action !== null &&
                    action.kind !== 'regenerate' &&
                    action.index === day.day_index
                  }
                  error={dayErrors[day.day_index] ?? null}
                  onToggleLock={() => toggleLock(day.day_index)}
                  onSwap={() => swapDay(day.day_index)}
                  onRemove={() => removeDay(day.day_index)}
                  onAddBack={() => addBackDay(day.day_index)}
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

            <div>
              <h2 className="text-heading text-ink-900">Weekly nutrition</h2>
              <p className="mt-1 text-label text-steel-400">
                {plan.nutrition_summary.coverage_note}
              </p>
              <dl className="mt-2 grid grid-cols-2 gap-2 text-body-lg text-ink-900 sm:grid-cols-3">
                <div>
                  <dt className="text-label text-steel-400">Calories</dt>
                  <dd>{plan.nutrition_summary.total_calories.toFixed(0)}</dd>
                </div>
                <div>
                  <dt className="text-label text-steel-400">Protein</dt>
                  <dd>{plan.nutrition_summary.total_protein_g.toFixed(0)}g</dd>
                </div>
                <div>
                  <dt className="text-label text-steel-400">Carbs</dt>
                  <dd>{plan.nutrition_summary.total_carbs_g.toFixed(0)}g</dd>
                </div>
                <div>
                  <dt className="text-label text-steel-400">Fat</dt>
                  <dd>{plan.nutrition_summary.total_fat_g.toFixed(0)}g</dd>
                </div>
                <div>
                  <dt className="text-label text-steel-400">Fiber</dt>
                  <dd>{plan.nutrition_summary.total_fiber_g.toFixed(0)}g</dd>
                </div>
                <div>
                  <dt className="text-label text-steel-400">Sodium</dt>
                  <dd>{plan.nutrition_summary.total_sodium_mg.toFixed(0)}mg</dd>
                </div>
              </dl>
            </div>

            <SharedIngredients
              shared={plan.shared_ingredients}
              purchasesSaved={plan.purchases_saved}
            />

            <PlanShoppingList
              list={plan.grocery_list}
              alreadyHave={plan.already_have}
              checked={checked}
              onToggle={toggleChecked}
            />
          </div>
        )}
      </div>
    </section>
  )
}
