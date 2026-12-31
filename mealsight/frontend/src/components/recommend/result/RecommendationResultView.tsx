import { FromYourPhoto } from '@/components/recommend/result/FromYourPhoto'
import { EscapeHatchLine } from '@/components/recommend/result/EscapeHatchLine'
import { CookableResult } from '@/components/recommend/result/CookableResult'
import { NoCookableResult } from '@/components/recommend/result/NoCookableResult'
import type { CookResponse } from '@/types/cook'
import type { RecommendationResult } from '@/types/recommendation'

interface RecommendationResultViewProps {
  result: RecommendationResult
  /** Identifies the run: the same key for the same recommendation however often it is shown or cooked. */
  runKey?: string
  /** The receipt of a meal already logged from this recommendation (kept when the page is left and returned to). */
  cooked?: CookResponse
  onCooked?: (response: CookResponse) => void
  /** An earlier result whose pantry has moved on: what its what-if explorer should say about that. */
  pantrySnapshotNote?: string | null
}

/**
 * Dispatches on top_recommendation.available — the backend's own real
 * signal (mealsight/agent/nodes/reason.py) for whether anything
 * cookable was found this run. Nothing in this view (or anything it
 * renders) animates: the run is over by the time this shows at all, and
 * this system's own motion rule permits animation only while something
 * is genuinely happening.
 */
export function RecommendationResultView({
  result,
  runKey,
  cooked,
  onCooked,
  pantrySnapshotNote = null,
}: RecommendationResultViewProps) {
  if (result.top_recommendation?.available) {
    return (
      <>
        <div className="mb-4">
          <FromYourPhoto result={result} />
        </div>
        <CookableResult
          result={result}
          idempotencyKey={runKey ? `recommend:${runKey}` : undefined}
          cooked={cooked}
          onCooked={onCooked}
        />
      </>
    )
  }
  return (
    <>
      <div className="mb-4">
        <FromYourPhoto result={result} />
      </div>
      <NoCookableResult result={result} pantrySnapshotNote={pantrySnapshotNote} />
      {result.escape_alternative && (
        <EscapeHatchLine
          alternative={result.escape_alternative}
          servings={result.unified_request?.servings}
        />
      )}
    </>
  )
}
