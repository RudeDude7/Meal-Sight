import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'

import { ApiError } from '@/api/client'
import { getRecipeByIngredients } from '@/api/recipes'
import { Button } from '@/components/primitives/Button'
import { recipePath } from '@/lib/recipePath'
import type { ReverseSearchResults } from '@/types/recipe'

/** How many recipes are listed before the rest are summarised as a count. Onion is in 84 of the 250. */
export const RECIPES_SHOWN = 8

type Load =
  | { status: 'idle' }
  | { status: 'loading' }
  | { status: 'ready'; data: ReverseSearchResults }
  | { status: 'error'; message: string }

interface RecipesUsingProps {
  /** The pantry item's own name: what the recipe search matches (it resolves synonyms itself). */
  name: string
  /** How the row names it to the user. */
  label: string
}

/**
 * "Recipes that use it", for an item that is about to expire. Collapsed until asked, and nothing is requested
 * until it is opened: a pantry can hold a dozen expiring items, and a dozen requests (and a dozen lists) on
 * render is not acceptable. The answer is what the recipe search already returns for one ingredient, every
 * recipe that has it, unranked: it does not say what else a recipe needs (the recipe page shows that), and it
 * is not ordered by how cookable the recipe is. Once fetched, closing and reopening reuses it.
 */
export function RecipesUsing({ name, label }: RecipesUsingProps) {
  const [open, setOpen] = useState(false)
  const [load, setLoad] = useState<Load>({ status: 'idle' })
  const controller = useRef<AbortController | null>(null)

  useEffect(() => () => controller.current?.abort(), [])

  function fetchRecipes(): void {
    controller.current?.abort()
    const next = new AbortController()
    controller.current = next
    setLoad({ status: 'loading' })
    getRecipeByIngredients([name], 0.6, next.signal)
      .then((data) => {
        if (!next.signal.aborted) setLoad({ status: 'ready', data })
      })
      .catch((err: unknown) => {
        if (next.signal.aborted) return
        setLoad({
          status: 'error',
          message: err instanceof ApiError ? err.message : 'Could not look up recipes just now.',
        })
      })
  }

  function toggle(): void {
    const opening = !open
    setOpen(opening)
    if (opening && (load.status === 'idle' || load.status === 'error')) fetchRecipes()
  }

  const shown = load.status === 'ready' ? load.data.results.slice(0, RECIPES_SHOWN) : []
  const more = load.status === 'ready' ? Math.max(0, load.data.total_matched - shown.length) : 0

  return (
    <div className="mt-1" data-testid="recipes-using">
      <Button
        variant="ghost"
        // Compact: this sits inside a row, under its other text, and a pantry can have a dozen of them.
        className="!px-0 !py-0 !text-label"
        onClick={toggle}
        aria-expanded={open}
        aria-label={`${open ? 'Hide' : 'Show'} recipes that use ${label}`}
        data-testid="recipes-using-toggle"
      >
        {open ? 'Hide recipes' : 'Recipes that use it'}
      </Button>

      {open && load.status === 'loading' && (
        <p className="text-label text-steel-400" role="status">
          Looking for recipes that use {label}…
        </p>
      )}
      {open && load.status === 'error' && (
        <div className="flex flex-wrap items-center gap-2">
          <p role="alert" className="text-label text-signal-negative">
            {load.message}
          </p>
          <Button variant="ghost" className="!px-0 !py-0 !text-label" onClick={fetchRecipes}>
            Try again
          </Button>
        </div>
      )}
      {open && load.status === 'ready' && load.data.total_matched === 0 && (
        <p className="text-label text-steel-400" data-testid="recipes-using-empty">
          No recipe in the collection uses {label}.
        </p>
      )}
      {open && load.status === 'ready' && shown.length > 0 && (
        <div data-testid="recipes-using-list">
          <ul className="mt-1 flex flex-col gap-1">
            {shown.map((recipe) => (
              <li key={recipe.id} className="text-label text-ink-900">
                <Link to={recipePath(recipe.id)} className="underline hover:text-ink-600">
                  {recipe.name}
                </Link>
                {recipe.cook_time_minutes ? (
                  <span className="text-steel-400"> · {recipe.cook_time_minutes} min</span>
                ) : null}
              </li>
            ))}
          </ul>
          {more > 0 && (
            <p className="mt-1 text-label text-steel-400" data-testid="recipes-using-more">
              and {more} more recipe{more === 1 ? '' : 's'} use{more === 1 ? 's' : ''} it
            </p>
          )}
        </div>
      )}
    </div>
  )
}
