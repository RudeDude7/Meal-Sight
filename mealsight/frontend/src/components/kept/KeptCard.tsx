import { useState } from 'react'
import { Link } from 'react-router-dom'

import { ApiError } from '@/api/client'
import { addGroceryItem } from '@/api/grocery'
import { dropKept } from '@/api/kept'
import { RecreatedSection } from '@/components/history/RecreatedSection'
import { Button } from '@/components/primitives/Button'
import { FillBar } from '@/components/primitives/FillBar'
import { Stamp } from '@/components/primitives/Stamp'
import { Ticket } from '@/components/primitives/Ticket'
import { CookThis } from '@/components/recommend/result/CookThis'
import { STALE_AFTER_DAYS } from '@/lib/kept'
import type { CookResponse } from '@/types/cook'
import type { KeptStatus } from '@/types/kept'
import type { GroceryListItem } from '@/types/pantry'

interface KeptCardProps {
  status: KeptStatus
  /** Something changed (an item added to the list): the page should look again. */
  onChanged: () => void
  /** The commitment was dropped on purpose, with the items that left the list. */
  onDropped: (removed: GroceryListItem[]) => void
  /** The recipe was cooked from here. */
  onCooked: (receipt: CookResponse) => void
  /** Show the Cook action in this card. False where the recommendation on screen already has its own. */
  showCook: boolean
  /** Offer to open the recipe (it is not otherwise on screen). */
  showRecipeToggle: boolean
  /** Link to the grocery list, where this card's items are listed. False on the grocery page itself. */
  showGroceryLink?: boolean
}

/**
 * The recommendation the user is working toward, and how close the pantry is to it. Progress is the PANTRY's, not the
 * ticks': a tick means bought, the pantry means you have it, so stocking by any route (a photo, a hand-add, the grocery
 * list) moves it the same way. When the pantry has what the recipe needs, Cook appears. Nothing here ever drops the
 * commitment on its own: a week on it says how long, a removed recipe says so, a pantry that has changed says what the
 * recipe needs now, and the only way out is Drop.
 */
export function KeptCard({
  status,
  onChanged,
  onDropped,
  onCooked,
  showCook,
  showRecipeToggle,
  showGroceryLink = false,
}: KeptCardProps) {
  const kept = status.kept
  const [confirmingDrop, setConfirmingDrop] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [showRecipe, setShowRecipe] = useState(false)
  if (!kept) return null

  const exists = status.recipe_exists !== false
  const total = status.total ?? kept.item_names.length
  const have = status.have ?? 0
  const age = status.age_days ?? 0
  const stillNeeded = status.still_needed ?? []
  const newlyMissing = status.newly_missing ?? []
  // The matcher says it can be cooked from the pantry now (the rule a recommendation uses); all = also everything it was kept for is in.
  const ready = status.ready === true && exists
  const complete = ready && stillNeeded.length === 0
  const progressLabel = `${have} of ${total} ingredients now in your pantry`

  async function handleDrop(): Promise<void> {
    setBusy(true)
    setError(null)
    try {
      const result = await dropKept(true)
      onDropped(result.removed)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not drop it.')
    } finally {
      setBusy(false)
      setConfirmingDrop(false)
    }
  }

  async function handleAddNewlyMissing(): Promise<void> {
    setBusy(true)
    setError(null)
    try {
      for (const name of newlyMissing) await addGroceryItem(name, null, null)
      onChanged()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not add those to the list.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div data-testid="kept-card">
      <Ticket padding="compact">
        <div className="flex flex-wrap items-center gap-3">
          {!exists ? (
            <Stamp signal="negative">recipe removed</Stamp>
          ) : complete ? (
            <Stamp signal="positive">ready to cook</Stamp>
          ) : (
            <Stamp signal="info">working toward</Stamp>
          )}
          <h2 className="text-heading text-ink-900">
            {kept.recipe_name}
            {kept.servings ? ` · ${kept.servings} serving${kept.servings === 1 ? '' : 's'}` : ''}
          </h2>
        </div>

        {!exists ? (
          <p className="mt-2 text-body-lg text-ink-900" data-testid="kept-removed">
            This recipe is no longer in the recipe database, so it cannot be cooked. Drop it to take
            what you were shopping for off your list.
          </p>
        ) : (
          <div className="mt-3 flex flex-col gap-2">
            <FillBar value={total === 0 ? 0 : have / total} label={progressLabel} />
            <p className="text-body-lg text-ink-900" data-testid="kept-progress">
              {progressLabel}.
            </p>
            {stillNeeded.length > 0 && (
              <p className="text-label text-ink-600" data-testid="kept-still-needed">
                Still needed: {stillNeeded.join(', ')}.
              </p>
            )}
            {ready ? (
              <p className="text-body-lg text-ink-900" data-testid="kept-ready">
                {complete
                  ? 'You have what it needs.'
                  : `You can cook it now without ${stillNeeded.join(', ')}, or shop for them first.`}
              </p>
            ) : have === total && total > 0 ? (
              <p className="text-label text-signal-info">
                Everything you were missing is in your pantry, but the recipe still cannot be cooked
                {status.critical_missing && status.critical_missing.length > 0
                  ? `: it needs ${status.critical_missing.join(', ')}`
                  : ''}
                .
              </p>
            ) : null}
          </div>
        )}

        {exists && newlyMissing.length > 0 && (
          <div className="mt-3 flex flex-wrap items-center gap-3" data-testid="kept-newly-missing">
            <p className="text-label text-signal-info">
              Your pantry has changed since you kept this: it now also needs{' '}
              {newlyMissing.join(', ')}.
            </p>
            <Button
              variant="secondary"
              onClick={() => void handleAddNewlyMissing()}
              disabled={busy}
            >
              Add to my list
            </Button>
          </div>
        )}

        {age >= STALE_AFTER_DAYS && (
          <p className="mt-3 text-label text-steel-400" data-testid="kept-stale">
            You kept this {age} days ago and have not cooked it yet. It stays here until you cook it
            or drop it.
          </p>
        )}

        {ready && showCook && kept.recipe_id && (
          <div className="mt-3" data-testid="kept-cook">
            <CookThis
              recipeId={kept.recipe_id}
              defaultServings={kept.servings ?? 2}
              cuisine={null}
              // The same key the recommendation's own Cook uses: cooking from either place is one cook, never two.
              idempotencyKey={`recommend:${kept.session_id}`}
              onCooked={(receipt) => onCooked(receipt)}
            />
          </div>
        )}

        {error && (
          <p role="alert" className="mt-3 text-label text-signal-negative">
            {error}
          </p>
        )}

        <div className="mt-3 flex flex-wrap items-center gap-2">
          {showGroceryLink && (
            <Link to="/grocery-list" className="text-label underline hover:text-ink-600">
              See these on your grocery list
            </Link>
          )}
          {exists && showRecipeToggle && (
            <Button
              variant="ghost"
              onClick={() => setShowRecipe((open) => !open)}
              aria-expanded={showRecipe}
            >
              {showRecipe ? 'Hide the recipe' : 'Show the recipe'}
            </Button>
          )}
          {!confirmingDrop ? (
            <Button
              variant="ghost"
              className="text-signal-negative hover:text-signal-negative"
              onClick={() => setConfirmingDrop(true)}
              disabled={busy}
            >
              Drop this
            </Button>
          ) : (
            <div className="flex flex-wrap items-center gap-2" data-testid="kept-drop-confirm">
              <span className="text-label text-ink-600">
                Drop {kept.recipe_name}? The items nothing has been bought for leave your grocery
                list.
              </span>
              <Button
                variant="secondary"
                className="border-signal-negative text-signal-negative hover:bg-signal-negative/10"
                onClick={() => void handleDrop()}
                disabled={busy}
              >
                {busy ? 'Dropping…' : 'Yes, drop it'}
              </Button>
              <Button variant="ghost" onClick={() => setConfirmingDrop(false)} disabled={busy}>
                Keep it
              </Button>
            </div>
          )}
        </div>

        {showRecipe && exists && (
          <div className="mt-4">
            <RecreatedSection
              recipeId={kept.recipe_id}
              servings={kept.servings}
              caveat="The recipe as it is in the database now. What you have, and what is still needed, is above."
            />
          </div>
        )}
      </Ticket>
    </div>
  )
}
