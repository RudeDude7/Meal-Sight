import { useEffect, useState } from 'react'

import { ApiError } from '@/api/client'
import { getScaledRecipe } from '@/api/recipes'
import { NutritionPanel } from '@/components/recommend/result/NutritionPanel'
import { Stamp } from '@/components/primitives/Stamp'
import type { ScaledRecipeResponse } from '@/types/recipe'

type RecreatedState =
  | { status: 'loading' }
  | { status: 'ready'; data: ScaledRecipeResponse }
  | { status: 'unavailable'; message: string }

interface RecreatedSectionProps {
  recipeId: string
  /** The serving count the record kept, or null to let the recipe's own default stand. */
  servings: number | null
  /** The one line saying what is, and is not, being shown. */
  caveat: string
}

/**
 * The recipe itself, rebuilt now from the recipe database at the recorded serving count: ingredients, steps,
 * nutrition. It says nothing about what you had, and it is labelled as rebuilt so it is never mistaken for the
 * original. Shared by both History tabs (a cooked meal and a past request).
 */
export function RecreatedSection({ recipeId, servings, caveat }: RecreatedSectionProps) {
  const [recreated, setRecreated] = useState<RecreatedState>({ status: 'loading' })

  useEffect(() => {
    const controller = new AbortController()
    getScaledRecipe(recipeId, servings, controller.signal)
      .then((data) => setRecreated({ status: 'ready', data }))
      .catch((err: unknown) => {
        if (controller.signal.aborted) return
        setRecreated({
          status: 'unavailable',
          message:
            err instanceof ApiError && err.status === 404
              ? 'This recipe is no longer in the recipe database, so it cannot be rebuilt.'
              : 'Could not rebuild the recipe just now.',
        })
      })
    return () => controller.abort()
  }, [recipeId, servings])

  return (
    <section aria-label="Recreated" className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-2">
        <Stamp signal="active">recreated</Stamp>
        <span className="text-label text-steel-400">
          rebuilt now from the recipe database
          {servings ? ` for ${servings} serving${servings === 1 ? '' : 's'}` : ''}
        </span>
      </div>
      <p className="text-label text-steel-400">{caveat}</p>

      {recreated.status === 'loading' && (
        <p className="text-body-lg text-steel-400">Rebuilding the recipe…</p>
      )}
      {recreated.status === 'unavailable' && (
        <p role="alert" className="text-body-lg text-signal-negative">
          {recreated.message}
        </p>
      )}
      {recreated.status === 'ready' && <RecreatedRecipe data={recreated.data} />}
    </section>
  )
}

function RecreatedRecipe({ data }: { data: ScaledRecipeResponse }) {
  const { recipe, scaled, nutrition } = data
  return (
    <div className="flex flex-col gap-6">
      <div>
        <h3 className="text-heading text-ink-900">{scaled.name}</h3>
        <p className="text-label text-steel-400">
          {scaled.cook_time_minutes ? `${scaled.cook_time_minutes} min` : 'Cook time unknown'}
          {scaled.cook_time_adjusted && scaled.cook_time_note ? ` (${scaled.cook_time_note})` : ''}
          {recipe.cuisine ? ` · ${recipe.cuisine}` : ''} · {scaled.target_servings} serving
          {scaled.target_servings === 1 ? '' : 's'}
        </p>
      </div>

      <div className="grid grid-cols-1 gap-8 lg:grid-cols-2">
        <div>
          <h4 className="text-heading text-ink-900">Ingredients</h4>
          <ul className="mt-2 flex flex-col gap-1">
            {scaled.ingredients.map((ing) => (
              <li key={ing.name} className="py-1 text-body-lg text-ink-900">
                {ing.quantity_display}
                {ing.unit ? ` ${ing.unit}` : ''} {ing.name}
                {ing.notes && ing.notes.length > 0 ? ` (${ing.notes.join('; ')})` : ''}
              </li>
            ))}
          </ul>
        </div>
        <div>
          <h4 className="text-heading text-ink-900">Steps</h4>
          <ol className="mt-2 flex flex-col gap-4">
            {recipe.steps.map((step, index) => (
              <li key={index} className="flex gap-3 text-body-lg text-ink-900">
                <span className="font-mono text-ink-600">{index + 1}.</span>
                <span>{step}</span>
              </li>
            ))}
          </ol>
        </div>
      </div>

      {nutrition && <NutritionPanel nutrition={nutrition} />}
    </div>
  )
}
