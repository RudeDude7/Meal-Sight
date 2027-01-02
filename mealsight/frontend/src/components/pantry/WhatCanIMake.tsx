import { useState } from 'react'

import { ApiError } from '@/api/client'
import { getCookableRecipes } from '@/api/recipes'
import { Button } from '@/components/primitives/Button'
import { EmptyState } from '@/components/primitives/EmptyState'
import { Ticket } from '@/components/primitives/Ticket'
import type { ReverseMatchedRecipe } from '@/types/recipe'

interface WhatCanIMakeProps {
  pantryItemNames: string[]
}

/**
 * "What can I make with what I have", placed on the Pantry page rather than a separate search page, and fed
 * the pantry's own item names. It asks the server for the recipes the WHOLE pantry can cook, ranked by how
 * much of each RECIPE the pantry covers (mode=cookable, the matcher's own rule, see
 * mealsight.recipe_engine.reverse_search). It used to score what fraction of the pantry a recipe used, which
 * falls as the pantry grows: on 103 items the best recipe scored 0.107 against a bar of 0.6, so the headline
 * button found nothing on a realistic pantry.
 */
export function WhatCanIMake({ pantryItemNames }: WhatCanIMakeProps) {
  const [results, setResults] = useState<ReverseMatchedRecipe[] | null>(null)
  const [total, setTotal] = useState(0)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function handleSearch(): Promise<void> {
    setLoading(true)
    setError(null)
    try {
      const response = await getCookableRecipes(pantryItemNames)
      setResults(response.results)
      setTotal(response.total_matched)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not search recipes.')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div>
      <div className="flex items-center justify-between">
        <h3 className="text-heading text-ink-900">What can I make?</h3>
        <Button
          variant="secondary"
          onClick={() => void handleSearch()}
          disabled={loading || pantryItemNames.length === 0}
        >
          {loading ? 'Searching…' : 'Find recipes'}
        </Button>
      </div>

      {error && <p className="mt-2 text-body-lg text-signal-negative">{error}</p>}

      {results !== null && (
        <div className="mt-3">
          {results.length === 0 ? (
            <EmptyState message="Nothing in your pantry covers enough of any recipe to cook it yet." />
          ) : (
            <div className="flex flex-col gap-2">
              {total > results.length && (
                <p className="text-label text-ink-600" data-testid="what-can-i-make-count">
                  Showing the best {results.length} of the {total} recipes your pantry can cook.
                </p>
              )}
              {results.map((recipe) => (
                <Ticket key={recipe.id} padding="compact">
                  <div className="flex items-center justify-between gap-3">
                    <div>
                      <p className="text-body-lg text-ink-900">{recipe.name}</p>
                      <p className="text-label text-steel-400">
                        {recipe.cuisine ?? 'cuisine unknown'} · you have{' '}
                        {recipe.matched_ingredient_names.join(', ')}
                      </p>
                      {(recipe.missing_ingredient_names ?? []).length > 0 && (
                        <p className="text-label text-steel-400">
                          missing {(recipe.missing_ingredient_names ?? []).join(', ')}
                        </p>
                      )}
                    </div>
                    <span className="font-mono text-label text-signal-active">
                      {Math.round(recipe.match_percentage * 100)}%
                    </span>
                  </div>
                </Ticket>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
