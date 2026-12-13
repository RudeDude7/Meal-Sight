import { useEffect, useState } from 'react'

import { ApiError } from '@/api/client'
import { getScaledRecipe } from '@/api/recipes'
import { NutritionPanel } from '@/components/recommend/result/NutritionPanel'
import { Stamp } from '@/components/primitives/Stamp'
import { Well } from '@/components/primitives/Well'
import { constraintSummary, recordedServings, splitRecordedResponse } from '@/lib/interactionView'
import type { ScaledRecipeResponse } from '@/types/recipe'
import type { InteractionRecord } from '@/types/profile'

interface InteractionDetailProps {
  interaction: InteractionRecord
}

type RecreatedState =
  | { status: 'loading' }
  | { status: 'ready'; data: ScaledRecipeResponse }
  | { status: 'unavailable'; message: string }

/**
 * An opened History entry, in two halves that are labelled for what they are.
 *
 * "As recorded" is what was stored when the request was made: the stored match score and the
 * verdict text (match, what was missing, substitutes, grocery list, the reasons), word for word. It is
 * never recomputed, because the pantry it was judged against no longer exists.
 *
 * "Recreated" is the recipe itself, rebuilt now from the recipe database at the serving count the
 * request recorded: ingredients, steps, nutrition. It says nothing about what you have, and it is
 * labelled as rebuilt so it is never mistaken for the original.
 */
export function InteractionDetail({ interaction }: InteractionDetailProps) {
  const recipeId = interaction.recommended_recipe_id
  const servings = recordedServings(interaction.merged_constraints)
  const [recreated, setRecreated] = useState<RecreatedState>({ status: 'loading' })

  useEffect(() => {
    if (!recipeId) return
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

  const recorded = interaction.final_response
    ? splitRecordedResponse(interaction.final_response)
    : null
  const constraints = constraintSummary(interaction.merged_constraints)
  const recordedAt = new Date(interaction.created_at).toLocaleString()

  return (
    <div className="mt-4 flex flex-col gap-6 border-t border-ink-900/10 pt-4">
      <section aria-label="As recorded" className="flex flex-col gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <Stamp signal="info">as recorded</Stamp>
          <span className="text-label text-steel-400">{recordedAt}, exactly as stored</span>
        </div>

        {constraints.length > 0 && (
          <p className="text-body text-ink-600">You asked for: {constraints.join(' · ')}</p>
        )}

        {interaction.top_match_score !== null && (
          <div className="flex items-center gap-2">
            <span className="font-mono text-body-lg text-ink-900">
              {Math.round(interaction.top_match_score * 100)}%
            </span>
            <span className="text-label text-steel-400">ingredient match at the time</span>
            <Stamp signal={interaction.any_cookable ? 'positive' : 'negative'}>
              {interaction.any_cookable ? 'cookable' : 'missing items'}
            </Stamp>
          </div>
        )}

        {recorded ? (
          <Well className="p-4">
            <p className="whitespace-pre-wrap text-body text-ink-900">{recorded.verdict}</p>
          </Well>
        ) : (
          <p className="text-body text-steel-400">No response text was stored for this request.</p>
        )}

        {recorded?.hadRecipeText && interaction.final_response && (
          <details>
            <summary className="cursor-pointer text-label text-ink-600">
              Show the whole response as it was stored
            </summary>
            <Well className="mt-2 p-4">
              <p className="whitespace-pre-wrap text-body text-ink-900">
                {interaction.final_response}
              </p>
            </Well>
          </details>
        )}
      </section>

      {recipeId && (
        <section aria-label="Recreated" className="flex flex-col gap-4">
          <div className="flex flex-wrap items-center gap-2">
            <Stamp signal="active">recreated</Stamp>
            <span className="text-label text-steel-400">
              rebuilt now from the recipe database
              {servings ? ` for ${servings} serving${servings === 1 ? '' : 's'}` : ''}
            </span>
          </div>
          <p className="text-label text-steel-400">
            This is the recipe, not what you had. Which ingredients you had, and the match above,
            are as recorded and are not recomputed against today's pantry.
          </p>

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
      )}
    </div>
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
