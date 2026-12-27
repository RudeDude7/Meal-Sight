import { useEffect, useState } from 'react'

import { ApiError } from '@/api/client'
import { getScaledRecipe } from '@/api/recipes'
import { Stamp } from '@/components/primitives/Stamp'
import { RecipeLink } from '@/components/recipe/RecipeLink'
import { RecreatedRecipe } from '@/components/recipe/RecreatedRecipe'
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
      {recreated.status === 'ready' && (
        <>
          <RecreatedRecipe data={recreated.data} />
          <p className="text-label text-steel-400">
            <RecipeLink recipeId={recipeId} servings={servings}>
              Open the recipe page
            </RecipeLink>
          </p>
        </>
      )}
    </section>
  )
}
