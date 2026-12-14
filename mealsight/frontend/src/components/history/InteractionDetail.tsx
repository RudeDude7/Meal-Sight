import { RecreatedSection } from '@/components/history/RecreatedSection'
import { Stamp } from '@/components/primitives/Stamp'
import { Well } from '@/components/primitives/Well'
import { constraintSummary, recordedServings, splitRecordedResponse } from '@/lib/interactionView'
import type { InteractionRecord } from '@/types/profile'

interface InteractionDetailProps {
  interaction: InteractionRecord
}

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
        <RecreatedSection
          recipeId={recipeId}
          servings={servings}
          caveat="This is the recipe, not what you had. The match above is as recorded, not recomputed against today's pantry."
        />
      )}
    </div>
  )
}
