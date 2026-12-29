import { useState } from 'react'
import { Link } from 'react-router-dom'

import { Button } from '@/components/primitives/Button'
import type { RecommendationResult } from '@/types/recommendation'

/**
 * One line under a result that kept the cuisine the user named although nothing of it is cookable: the best dish they
 * can cook right now, for someone who would rather eat than shop. Not a second card and never the headline; it can be
 * dismissed, and a dismissed line stays gone for this result.
 */
export function EscapeHatchLine({
  alternative,
  servings,
}: {
  alternative: NonNullable<RecommendationResult['escape_alternative']>
  servings?: number | null
}) {
  const [dismissed, setDismissed] = useState(false)
  if (dismissed) return null
  const query = servings ? `?servings=${servings}` : ''
  return (
    <p
      className="mt-3 flex flex-wrap items-center gap-x-3 text-label text-ink-700"
      data-testid="escape-hatch"
    >
      <span>{alternative.name} is ready to cook now, if you’d rather eat than shop.</span>
      <Link
        to={`/recipe/${alternative.recipe_id}${query}`}
        className="text-ink-900 underline"
        data-testid="escape-hatch-link"
      >
        See it
      </Link>
      <Button variant="ghost" className="px-0 py-0 text-label" onClick={() => setDismissed(true)}>
        Dismiss
      </Button>
    </p>
  )
}
