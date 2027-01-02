import { useEffect, useState } from 'react'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'

import { ApiError } from '@/api/client'
import { getPantryCheck, getScaledRecipe, type PantryCheck } from '@/api/recipes'
import { PageError } from '@/components/common/PageError'
import { PageLoading } from '@/components/common/PageLoading'
import { Button } from '@/components/primitives/Button'
import { RecreatedRecipe } from '@/components/recipe/RecreatedRecipe'
import { CheckYouHave } from '@/components/recommend/result/CheckYouHave'
import { CookThis } from '@/components/recommend/result/CookThis'
import { cookEntryFor, rememberReceipt, startAnotherCook, type CookEntry } from '@/lib/recipeCook'
import type { ScaledRecipeResponse } from '@/types/recipe'

const MIN_SERVINGS = 1
const MAX_SERVINGS = 100 // the same bound the API enforces

type LoadState =
  | { status: 'loading' }
  | { status: 'ready'; data: ScaledRecipeResponse }
  | { status: 'not_found' }
  | { status: 'error'; message: string }

/** The serving count in the address (?servings=4), or null when it is absent or not a whole number in range. */
function servingsFromQuery(raw: string | null): number | null {
  if (raw === null || !/^\d+$/.test(raw)) return null
  const value = Number(raw)
  return value >= MIN_SERVINGS && value <= MAX_SERVINGS ? value : null
}

/**
 * One recipe on its own page, at /recipe/:recipeId: the recipe as the recipe database holds it, scaled to a serving
 * count, with the cook action. It does not rank or recommend, so it never says a recipe is cookable; it does read the
 * pantry once, to say what is missing BEFORE the Cook button (the same warning a plan day gives). The serving count lives in the address, so a reload or a shared
 * link shows the same page.
 */
export function Recipe() {
  const { recipeId = '' } = useParams()
  const [searchParams, setSearchParams] = useSearchParams()
  const navigate = useNavigate()
  const servings = servingsFromQuery(searchParams.get('servings'))
  const [load, setLoad] = useState<LoadState>({ status: 'loading' })
  const [refreshing, setRefreshing] = useState(false)
  const [attempt, setAttempt] = useState(0)
  // The cook lives with the recipe, not with this visit: its key and its receipt are kept in this browser, so a
  // reload sends the same key (a repeat is a replay, never a second meal) and shows the meal as logged.
  const [cook, setCook] = useState<CookEntry>(() => cookEntryFor(recipeId))
  // What the pantry can supply for this recipe, read when the page opens: said before the Cook button.
  const [check, setCheck] = useState<PantryCheck | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    setCheck(null)
    getPantryCheck(recipeId, controller.signal)
      .then(setCheck)
      .catch(() => undefined) // the recipe is still shown and can still be cooked; only the warning is lost
    return () => controller.abort()
  }, [recipeId])

  useEffect(() => {
    const controller = new AbortController()
    setRefreshing(true)
    getScaledRecipe(recipeId, servings, controller.signal)
      .then((data) => {
        setLoad({ status: 'ready', data })
        setRefreshing(false)
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return
        setRefreshing(false)
        if (err instanceof ApiError && err.status === 404) setLoad({ status: 'not_found' })
        else
          setLoad({
            status: 'error',
            message: err instanceof ApiError ? err.message : 'Could not load this recipe.',
          })
      })
    return () => controller.abort()
  }, [recipeId, servings, attempt])

  // A different recipe has its own cook.
  useEffect(() => {
    setLoad({ status: 'loading' })
    setCook(cookEntryFor(recipeId))
  }, [recipeId])

  const canGoBack = typeof window !== 'undefined' && (window.history.state?.idx ?? 0) > 0
  const back = (
    <Button
      variant="ghost"
      onClick={() => {
        if (canGoBack) navigate(-1)
        else navigate('/')
      }}
    >
      ← Back
    </Button>
  )

  if (load.status === 'loading') {
    return (
      <section className="rounded-sm bg-paper-raised p-8">
        <h1 className="text-title text-ink-900">Recipe</h1>
        <div className="mt-6">
          <PageLoading label="Loading the recipe…" />
        </div>
      </section>
    )
  }

  if (load.status === 'not_found') {
    return (
      <section className="rounded-sm bg-paper-raised p-8">
        <h1 className="text-title text-ink-900">Recipe</h1>
        <p role="alert" className="mt-6 text-body-lg text-ink-900">
          This recipe is not in the recipe database. It may have been removed since it was saved.
        </p>
        <div className="mt-4">{back}</div>
      </section>
    )
  }

  if (load.status === 'error') {
    return (
      <section className="rounded-sm bg-paper-raised p-8">
        <h1 className="text-title text-ink-900">Recipe</h1>
        <div className="mt-6">
          <PageError
            message={load.message}
            onRetry={() => {
              setLoad({ status: 'loading' })
              setAttempt((n) => n + 1)
            }}
          />
        </div>
        <div className="mt-4">{back}</div>
      </section>
    )
  }

  const { data } = load
  const target = data.scaled.target_servings

  function setServings(next: number): void {
    const clamped = Math.min(MAX_SERVINGS, Math.max(MIN_SERVINGS, next))
    setSearchParams({ servings: String(clamped) }, { replace: true })
  }

  return (
    <section className="flex flex-col gap-6 rounded-sm bg-paper-raised p-8">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-title text-ink-900">{data.scaled.name}</h1>
        {back}
      </div>

      <div className="flex flex-wrap items-center gap-3" data-testid="servings-control">
        <span className="text-body-lg text-ink-600">Servings</span>
        <Button
          variant="secondary"
          aria-label="Fewer servings"
          onClick={() => setServings(target - 1)}
          disabled={target <= MIN_SERVINGS || refreshing}
        >
          −
        </Button>
        <output aria-live="polite" className="font-mono text-body-lg text-ink-900">
          {target}
        </output>
        <Button
          variant="secondary"
          aria-label="More servings"
          onClick={() => setServings(target + 1)}
          disabled={target >= MAX_SERVINGS || refreshing}
        >
          +
        </Button>
        {refreshing && <span className="text-label text-steel-400">Updating…</span>}
      </div>

      <RecreatedRecipe data={data} />

      <CheckYouHave names={check?.assumed_staples ?? []} />

      <div data-testid="recipe-cook">
        <CookThis
          // The form's own serving count starts from this page's; it is rebuilt when that changes, unless a
          // cook has been logged (its receipt stays).
          key={cook.receipt ? 'cooked' : `servings-${target}`}
          recipeId={recipeId}
          defaultServings={target}
          cuisine={data.recipe.cuisine}
          missingNames={check?.missing_ingredient_names ?? []}
          missingSubject="recipe"
          ingredientCount={data.recipe.ingredients.length}
          idempotencyKey={cook.key}
          cooked={cook.receipt}
          onCooked={(response) => setCook(rememberReceipt(recipeId, cook, response))}
        />
        {cook.receipt && (
          <div className="mt-2">
            <Button variant="ghost" onClick={() => setCook(startAnotherCook(recipeId))}>
              Cook it again
            </Button>
          </div>
        )}
      </div>
    </section>
  )
}
