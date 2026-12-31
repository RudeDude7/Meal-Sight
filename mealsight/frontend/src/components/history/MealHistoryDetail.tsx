import { countNoun } from '@/lib/plurals'
import { RecreatedSection } from '@/components/history/RecreatedSection'
import { Stamp } from '@/components/primitives/Stamp'
import type { MealHistoryEntry } from '@/types/profile'

interface MealHistoryDetailProps {
  meal: MealHistoryEntry
  /** The rating as it stands now (the ticket lets you rate it while it is open). */
  rating: number | null
}

/**
 * An opened cooked meal, in the same two labelled halves as an opened request.
 *
 * "As recorded" is what the log kept when you cooked it: the date, the servings made, the rating, the
 * ingredients that were used and any note. "Recreated" is the recipe rebuilt now from the recipe database at
 * the serving count you cooked, so it can differ from what you actually did, and says so.
 */
export function MealHistoryDetail({ meal, rating }: MealHistoryDetailProps) {
  const used = meal.ingredients_used ?? []
  return (
    <div className="mt-4 flex flex-col gap-6 border-t border-ink-900/10 pt-4">
      <section aria-label="As recorded" className="flex flex-col gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <Stamp signal="info">as recorded</Stamp>
          <span className="text-label text-steel-400">
            cooked {new Date(meal.cooked_at).toLocaleString()}, exactly as logged
          </span>
        </div>
        <p className="text-body text-ink-900">
          {meal.servings_made
            ? `${countNoun(meal.servings_made, 'serving')} made`
            : 'Servings not recorded'}
          {rating !== null ? ` · rated ${rating}/5` : ' · not rated yet'}
        </p>
        {used.length > 0 && (
          <div>
            <h4 className="text-label text-ink-600">Ingredients used</h4>
            <p className="text-body text-ink-900">{used.join(', ')}</p>
          </div>
        )}
        {meal.notes && <p className="text-body text-ink-900">Note: {meal.notes}</p>}
      </section>

      {meal.recipe_id ? (
        <RecreatedSection
          recipeId={meal.recipe_id}
          servings={meal.servings_made}
          caveat="This is the recipe, not necessarily what you did. What you used and rated is as recorded above."
        />
      ) : (
        <p className="text-body text-steel-400">
          This meal was logged without a recipe, so there is nothing to rebuild.
        </p>
      )}
    </div>
  )
}
