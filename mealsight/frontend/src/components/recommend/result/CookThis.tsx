import { countNoun } from '@/lib/plurals'
import { useState } from 'react'

import { postCook } from '@/api/cook'
import { ApiError } from '@/api/client'
import { CookMissingWarning } from '@/components/common/CookMissingWarning'
import { Button } from '@/components/primitives/Button'
import { Stamp } from '@/components/primitives/Stamp'
import { Well } from '@/components/primitives/Well'
import { CookReceipt } from '@/components/recommend/result/CookReceipt'
import { PantryNow } from '@/components/recommend/result/PantryNow'
import { cameOffSentence } from '@/lib/cookedSentence'
import { isMostlyMissing } from '@/lib/cookDisplay'
import type { CookResponse } from '@/types/cook'

interface CookThisProps {
  recipeId: string
  defaultServings: number
  /** Used only to describe a preference-score change in plain language, if one happened. */
  cuisine: string | null
  /**
   * A key that is the same for the same real cooking event, so a second click, a retry or a re-render is a replay
   * and never a second deduction. Omitted, the server derives one from the recipe and a 30-second window.
   */
  idempotencyKey?: string
  /** Called once, with the server's response, when the cook was logged. */
  onCooked?: (response: CookResponse, rating: number | null) => void
  /** What the pantry cannot supply for this cook, said before the button and again in the receipt. */
  missingNames?: string[]
  /** What is being cooked, as a noun, for that warning ("day", "recipe"). */
  missingSubject?: string
  /** What happens to the missing items afterwards, when the caller knows. */
  missingNote?: string
  /**
   * How many ingredient lines the recipe has, when the caller knows. With it, a recipe with more than half its lines
   * missing asks "cook anyway?" before logging (see isMostlyMissing); without it the warning stands alone.
   */
  ingredientCount?: number
  /** The receipt of a cook logged earlier (kept with a restored recommendation): shown, never offered again. */
  cooked?: CookResponse
}

type Status = 'form' | 'confirming' | 'submitting' | 'success' | 'error'

function preferenceChangeText(
  cuisine: string | null,
  before: CookResponse['preferences_before'],
  after: CookResponse['preferences_after'],
): string | null {
  if (!cuisine || !before || !after) return null
  const beforeScore = before.cuisine_preferences[cuisine] ?? 0
  const afterScore = after.cuisine_preferences[cuisine] ?? 0
  if (afterScore === beforeScore) return null
  const direction = afterScore > beforeScore ? 'up' : 'down'
  return `${cuisine} preference moved ${direction}: ${beforeScore.toFixed(2)} → ${afterScore.toFixed(2)}`
}

/**
 * A second "cook this" for the same cooking event: the server replayed the first answer and recorded nothing, so
 * this says so, and shows what the pantry holds now. It never shows the first cook's receipt as if it had just
 * happened ("Butter 500 g → 475 g" would claim a deduction that did not take place).
 */
function AlreadyCooked({ response, rating }: { response: CookResponse; rating: number | null }) {
  return (
    <div data-testid="already-cooked">
      <Well className="flex flex-col gap-3 p-4">
        <div className="flex items-center gap-3">
          <Stamp signal="positive">already cooked</Stamp>
        </div>
        <p className="text-body-lg text-ink-900">
          You already cooked this: {response.meal.recipe_name},{' '}
          {countNoun(response.meal.servings_made ?? 1, 'serving')} on {response.meal.date}. Nothing
          was logged again and nothing more was taken off your pantry.
        </p>
        {rating !== null && rating !== response.meal.rating && (
          <p className="text-label text-signal-info">
            The rating you just chose was not recorded. You can rate this meal on the History page.
          </p>
        )}
        <PantryNow deducted={response.deducted} />
      </Well>
    </div>
  )
}

/**
 * Confirms servings, optionally captures a 1-5 rating, POSTs to
 * /api/cook. On success this is the SUCCESS state pattern: a signal-
 * positive Stamp, upright, plus what was actually logged and changed —
 * never just a generic "done" toast. An idempotent replay (the same
 * idempotency_key computed twice — see cook.py's own module docstring)
 * is rendered as this exact same success view, not an error: the meal
 * really was logged, whether this is the first time this endpoint
 * computed that or the second time it replayed the first answer.
 */
export function CookThis({
  recipeId,
  defaultServings,
  cuisine,
  idempotencyKey,
  onCooked,
  cooked,
  missingNames = [],
  missingSubject = 'recipe',
  missingNote,
  ingredientCount,
}: CookThisProps) {
  const [servings, setServings] = useState(defaultServings)
  const [rating, setRating] = useState<number | null>(null)
  const [status, setStatus] = useState<Status>(cooked ? 'success' : 'form')
  const [response, setResponse] = useState<CookResponse | null>(cooked ?? null)
  const [error, setError] = useState<string | null>(null)

  const needsConfirm = isMostlyMissing(missingNames.length, ingredientCount)

  /** The Cook button: a recipe that is mostly missing asks first; everything else goes straight through. */
  function handleCookClick(): void {
    if (needsConfirm && status !== 'confirming') {
      setStatus('confirming')
      return
    }
    void handleCook()
  }

  async function handleCook(): Promise<void> {
    setStatus('submitting')
    setError(null)
    try {
      const result = await postCook({
        recipe_id: recipeId,
        servings_made: servings,
        rating,
        ...(idempotencyKey ? { idempotency_key: idempotencyKey } : {}),
      })
      setResponse(result)
      setStatus('success')
      onCooked?.(result, rating)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not log this as cooked.')
      setStatus('error')
    }
  }

  if (status === 'success' && response?.idempotent_replay) {
    return <AlreadyCooked response={response} rating={rating} />
  }

  if (status === 'success' && response) {
    const changeText = preferenceChangeText(
      cuisine,
      response.preferences_before,
      response.preferences_after,
    )
    return (
      <Well className="flex flex-col gap-3 p-4">
        <div className="flex items-center gap-3">
          <Stamp signal="positive">cooked</Stamp>
        </div>
        <p className="text-body-lg text-ink-900">
          Logged {response.meal.recipe_name} —{' '}
          {countNoun(response.meal.servings_made ?? 1, 'serving')} on {response.meal.date}
          {response.meal.rating !== null ? `, rated ${response.meal.rating}/5` : ''}.
        </p>

        {(response.deducted.length === 0 || missingNames.length > 0) && (
          <p className="text-body-lg text-ink-900" data-testid="cook-honest-line">
            {cameOffSentence(response.deducted.length, response.skipped.length)}
            {missingNames.length > 0 &&
              ` It was missing ${missingNames.join(', ')}, which the pantry did not hold.`}
          </p>
        )}

        <CookReceipt
          deducted={response.deducted}
          skipped={response.skipped}
          error={response.pantry_deduction_error}
        />

        {changeText && (
          <p className="text-body-lg text-ink-900" data-testid="cook-preference-change">
            {changeText}
          </p>
        )}
      </Well>
    )
  }

  return (
    <Well className="flex flex-col gap-4 p-4">
      <h3 className="text-heading text-ink-900">Cook this?</h3>

      <CookMissingWarning
        names={missingNames}
        subject={missingSubject}
        note={missingNote}
        total={ingredientCount}
      />

      <div className="flex flex-wrap items-end gap-4">
        <label className="flex flex-col gap-1">
          <span className="text-label text-ink-600">Servings made</span>
          <input
            type="number"
            min={1}
            value={servings}
            onChange={(event) => setServings(Math.max(1, Number(event.target.value)))}
            disabled={status === 'submitting'}
            className="w-16 rounded-sm border border-ink-900/10 bg-paper-raised px-3 py-2 text-body-lg text-ink-900"
          />
        </label>

        <div className="flex flex-col gap-1">
          <span className="text-label text-ink-600">Rating (optional)</span>
          <div className="flex gap-1">
            {[1, 2, 3, 4, 5].map((value) => (
              <button
                key={value}
                type="button"
                onClick={() => setRating(rating === value ? null : value)}
                disabled={status === 'submitting'}
                aria-pressed={rating === value}
                className={[
                  'h-8 w-8 rounded-sm border text-body-lg',
                  rating !== null && value <= rating
                    ? 'border-signal-active bg-signal-active/10 text-signal-active'
                    : 'border-ink-900/10 text-ink-600',
                ].join(' ')}
              >
                {value}
              </button>
            ))}
          </div>
        </div>

        {status !== 'confirming' && (
          <Button variant="primary" onClick={handleCookClick} disabled={status === 'submitting'}>
            {status === 'submitting' ? 'Logging…' : 'Cook This'}
          </Button>
        )}
      </div>

      {/* Asked, never refused: the pantry does not know everything a person owns. */}
      {status === 'confirming' && (
        <div
          className="flex flex-col gap-3 rounded-sm border border-signal-negative/40 bg-paper-1 p-3"
          data-testid="cook-confirm"
          role="group"
          aria-label="Confirm cooking a recipe that is mostly missing"
        >
          <p className="text-body-lg font-medium text-ink-900">
            You are missing {missingNames.length} of {ingredientCount} ingredients. Cook anyway?
          </p>
          <p className="text-body text-ink-900">
            Cooking logs the meal and takes off only what the pantry has. If you do have these and
            the pantry is out of date, go ahead; otherwise you may want to shop first.
          </p>
          <div className="flex flex-wrap gap-2">
            <Button variant="primary" onClick={() => void handleCook()}>
              Cook anyway
            </Button>
            <Button variant="secondary" onClick={() => setStatus('form')}>
              Not yet
            </Button>
          </div>
        </div>
      )}

      {/* NEGATIVE pattern for a genuine request failure — never reached
          on an idempotent replay, only on a real thrown ApiError. */}
      {status === 'error' && error && <p className="text-label text-signal-negative">{error}</p>}
    </Well>
  )
}
