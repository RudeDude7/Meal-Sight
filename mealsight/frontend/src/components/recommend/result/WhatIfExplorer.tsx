import { useCallback, useEffect, useRef, useState } from 'react'

import { addPantryItem } from '@/api/pantry'
import { getRecipe } from '@/api/recipes'
import { exploreWhatIf } from '@/api/recommend'
import { Button } from '@/components/primitives/Button'
import { Stamp } from '@/components/primitives/Stamp'
import { Ticket } from '@/components/primitives/Ticket'
import { Well } from '@/components/primitives/Well'
import {
  headline,
  INGREDIENTS_SHOWN,
  listNames,
  transitionBetween,
  unlockCaption,
  type Transition,
} from '@/lib/explore'
import { SufficiencyNote } from '@/components/sufficiency/SufficiencyNote'
import type { RecipeDetail } from '@/types/recipe'
import type { ExploreContext, ExploreRecipe, ExploreResult } from '@/types/recommendation'

const DEBOUNCE_MS = 120

interface WhatIfExplorerProps {
  explore: ExploreContext
  /**
   * Set when this result was brought back from an earlier visit and the pantry has changed (or cannot be told) since:
   * the what-if re-matches against the pantry saved INSIDE the recommendation, so it says so, as it does after an add.
   */
  snapshotNote?: string | null
}

/**
 * "What if I had these?" for a result where nothing is cookable. Ticking is hypothetical: each change re-runs the
 * same deterministic matcher the recommendation used, over the same shortlist, with the ticked ingredients added to
 * the pantry (no model call, so it answers in milliseconds). Nothing is added to the pantry unless the user presses
 * "Add these to my pantry", which goes through the ordinary add path.
 */
export function WhatIfExplorer({ explore, snapshotNote = null }: WhatIfExplorerProps) {
  const [ticked, setTicked] = useState<string[]>([])
  const [result, setResult] = useState<ExploreResult | null>(null)
  const [transition, setTransition] = useState<Transition | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [showAll, setShowAll] = useState(false)
  const [openRecipe, setOpenRecipe] = useState<{ id: string; detail: RecipeDetail | null } | null>(
    null,
  )
  const [adding, setAdding] = useState(false)
  const [addMessage, setAddMessage] = useState<string | null>(null)
  const previous = useRef<ExploreResult | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    const timer = window.setTimeout(() => {
      exploreWhatIf(explore, ticked, controller.signal)
        .then((next) => {
          setTransition(
            previous.current === null ? null : transitionBetween(previous.current, next),
          )
          previous.current = next
          setResult(next)
          setError(null)
        })
        .catch((caught: unknown) => {
          if (controller.signal.aborted) return
          setError(caught instanceof Error ? caught.message : 'Could not re-check the recipes.')
        })
    }, DEBOUNCE_MS)
    return () => {
      window.clearTimeout(timer)
      controller.abort()
    }
  }, [explore, ticked])

  const toggle = useCallback((name: string) => {
    setAddMessage(null)
    setTicked((current) =>
      current.includes(name) ? current.filter((n) => n !== name) : [...current, name],
    )
  }, [])

  const showRecipe = useCallback(async (recipe: ExploreRecipe) => {
    setOpenRecipe({ id: recipe.recipe_id, detail: null })
    try {
      const detail = await getRecipe(recipe.recipe_id)
      setOpenRecipe({ id: recipe.recipe_id, detail })
    } catch {
      setOpenRecipe(null)
    }
  }, [])

  async function addToPantry(): Promise<void> {
    if (!result || result.ticked.length === 0) return
    setAdding(true)
    setAddMessage(null)
    const failed: string[] = []
    for (const name of result.ticked) {
      try {
        await addPantryItem({
          name,
          quantity: null,
          unit: null,
          category: 'auto',
          mode: 'add',
        })
      } catch {
        failed.push(name)
      }
    }
    setAdding(false)
    const added = result.ticked.filter((n) => !failed.includes(n))
    setAddMessage(
      failed.length === 0
        ? `Added ${listNames(added)} to your pantry. This recommendation was made before they were there; ask again to have them counted.`
        : `Added ${added.length === 0 ? 'nothing' : listNames(added)}. Could not add ${listNames(failed)}.`,
    )
  }

  if (result === null) {
    return (
      <Well className="p-4" data-testid="explorer-loading">
        <p className="text-label text-steel-400">Checking what you could cook…</p>
        {error && <p className="mt-1 text-label text-signal-negative">{error}</p>}
      </Well>
    )
  }

  const shown = showAll ? result.ingredients : result.ingredients.slice(0, INGREDIENTS_SHOWN)
  const hidden = result.ingredients.length - shown.length
  const tickedAccepted = result.ticked

  return (
    <div className="flex flex-col gap-3" data-testid="whatif-explorer">
      <h3 className="text-heading text-ink-900">What if I had these?</h3>
      {snapshotNote && (
        <p className="text-label text-signal-info" role="status" data-testid="explore-snapshot">
          {snapshotNote}
        </p>
      )}
      <p className="text-label text-steel-400" data-testid="explore-hypothetical">
        Ticking is only a what-if. Nothing is added unless you press the button below.
      </p>
      <p className="text-label text-ink-600" data-testid="explore-scope">
        {`Searches the ${result.pool_size} ${result.pool_size === 1 ? 'recipe' : 'recipes'} shortlisted for your request, not every recipe; one outside it might still work.`}
        {result.excluded.length > 0 &&
          ` ${result.excluded.length} of the shortlist ${result.excluded.length === 1 ? 'was' : 'were'} left out: ${result.excluded
            .map((e) => `${e.name} ${e.reason}`)
            .join('; ')}.`}
        {(result.kept_despite_dislike ?? []).length > 0 &&
          ` Kept although ${listNames((result.kept_despite_dislike ?? []).map((e) => e.name))} ${
            (result.kept_despite_dislike ?? []).length === 1 ? 'contains' : 'contain'
          } something you dislike: nothing else on the shortlist is free of it.`}
        {result.unenforced_restrictions.length > 0 &&
          ` Not checked, because the system cannot verify it: ${listNames(result.unenforced_restrictions)}.`}
      </p>

      <Well className="p-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="text-label font-medium uppercase text-steel-400">Missing ingredients</p>
          <div className="flex gap-2">
            {result.ingredients.length > 0 && (
              <Button
                variant="ghost"
                onClick={() =>
                  setTicked((c) => [...new Set([...c, ...result.ingredients.map((i) => i.name)])])
                }
              >
                Tick all
              </Button>
            )}
            {ticked.length > 0 && (
              <Button variant="ghost" onClick={() => setTicked([])}>
                Clear
              </Button>
            )}
          </div>
        </div>
        <ul className="mt-2 flex flex-col gap-1">
          {tickedAccepted.map((name) => (
            <li key={`ticked-${name}`}>
              <label className="flex items-center gap-3 py-1">
                <input
                  type="checkbox"
                  checked
                  onChange={() => toggle(name)}
                  className="h-4 w-4 accent-ink-900"
                  aria-label={`Have ${name}`}
                />
                <span className="text-body-lg capitalize text-ink-900">{name}</span>
                <Stamp signal="info">pretending you have it</Stamp>
              </label>
            </li>
          ))}
          {shown.map((item) => (
            <li key={item.name} data-testid="explore-ingredient">
              <label className="flex flex-wrap items-center gap-x-3 py-1">
                <input
                  type="checkbox"
                  checked={false}
                  onChange={() => toggle(item.name)}
                  className="h-4 w-4 accent-ink-900"
                  aria-label={`Have ${item.name}`}
                />
                <span className="text-body-lg capitalize text-ink-900">{item.name}</span>
                {item.unlocks_alone > 0 ? (
                  <Stamp signal="positive">
                    {unlockCaption(item.unlocks_alone, item.needed_by)}
                  </Stamp>
                ) : (
                  <span className="text-label text-steel-400">
                    {unlockCaption(item.unlocks_alone, item.needed_by)}
                  </span>
                )}
              </label>
              {item.unlocks_alone > 0 && (
                <p className="ml-7 text-label text-steel-400">{listNames(item.unlocks)}</p>
              )}
            </li>
          ))}
        </ul>
        {hidden > 0 && (
          <Button variant="ghost" onClick={() => setShowAll(true)}>
            {`Show ${hidden} more`}
          </Button>
        )}
        {result.ingredients.length === 0 && tickedAccepted.length === 0 && (
          <p className="text-label text-steel-400">
            {result.considered === 0
              ? 'Every recipe on the shortlist was left out (see above), so there is nothing to search.'
              : 'Nothing missing across the shortlist.'}
          </p>
        )}
      </Well>

      {result.dropped_ticks.length > 0 && (
        <ul className="flex flex-col gap-1" data-testid="explore-dropped">
          {result.dropped_ticks.map((drop) => (
            <li key={drop.name} className="text-label text-signal-negative">
              {`Left out ${drop.name}: ${drop.reason}.`}
            </li>
          ))}
        </ul>
      )}

      <div aria-live="polite" className="flex flex-col gap-2" data-testid="explore-answer">
        <p className="text-body-lg text-ink-900">{headline(result)}</p>
        {transition && transition.opened.length > 0 && (
          <p className="text-label text-signal-positive">{`Now cookable: ${listNames(transition.opened)}.`}</p>
        )}
        {transition && transition.closed.length > 0 && (
          <p className="text-label text-signal-negative">
            {`No longer cookable: ${listNames(transition.closed)}.`}
          </p>
        )}
        {error && <p className="text-label text-signal-negative">{error}</p>}
      </div>

      {result.cookable.length > 0 && (
        <ul className="flex flex-col gap-2">
          {result.cookable.map((recipe) => (
            <li key={recipe.recipe_id}>
              <Ticket padding="compact">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-body-lg text-ink-900">{recipe.name}</span>
                  {recipe.newly_cookable && <Stamp signal="positive">now cookable</Stamp>}
                  <span className="text-label text-steel-400">{`match ${recipe.match_score.toFixed(2)}`}</span>
                  {recipe.cook_time_minutes !== null && (
                    <span className="text-label text-steel-400">{`${recipe.cook_time_minutes} min`}</span>
                  )}
                </div>
                {recipe.still_missing.length > 0 && (
                  <p className="mt-1 text-label text-steel-400">
                    {`Still missing, but not enough to stop you: ${listNames(recipe.still_missing)}.`}
                  </p>
                )}
                <SufficiencyNote sufficiency={recipe.sufficiency} />
                <Button variant="ghost" onClick={() => void showRecipe(recipe)}>
                  See full recipe
                </Button>
                {openRecipe?.id === recipe.recipe_id && (
                  <div className="mt-2">
                    {openRecipe.detail === null ? (
                      <p className="text-label text-steel-400">Loading the recipe…</p>
                    ) : (
                      <div className="flex flex-col gap-2">
                        <ul className="text-label text-ink-900">
                          {openRecipe.detail.ingredients.map((i) => (
                            <li key={i.name}>{i.name}</li>
                          ))}
                        </ul>
                        <ol className="list-decimal pl-5 text-label text-ink-900">
                          {openRecipe.detail.steps.map((step, index) => (
                            <li key={index}>{step}</li>
                          ))}
                        </ol>
                      </div>
                    )}
                  </div>
                )}
              </Ticket>
            </li>
          ))}
        </ul>
      )}

      {result.cookable.length === 0 && result.closest.length > 0 && result.ticked.length > 0 && (
        <p className="text-label text-steel-400">
          {`Closest: ${result.closest[0]?.name} still needs ${listNames(result.closest[0]?.still_missing ?? [])}.`}
        </p>
      )}

      {tickedAccepted.length > 0 && (
        <div className="flex flex-wrap items-center gap-3">
          <Button variant="secondary" onClick={() => void addToPantry()} disabled={adding}>
            {adding ? 'Adding…' : 'Add these to my pantry'}
          </Button>
          {addMessage && <p className="text-label text-ink-900">{addMessage}</p>}
        </div>
      )}
    </div>
  )
}
