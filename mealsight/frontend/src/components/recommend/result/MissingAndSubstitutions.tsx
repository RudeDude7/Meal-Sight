import { Link } from 'react-router-dom'

import { DislikeMark } from '@/components/common/DislikeMark'
import { shoppable, shoppableSections } from '@/lib/assumedAvailable'
import { useDislikedNames } from '@/lib/useDislikedNames'
import type { Importance } from '@/types/matching'
import type { GroceryList } from '@/types/pantry'
import type { SubstitutionResult } from '@/types/recipe'

interface MissingIngredient {
  name: string
  importance: Importance
  assumed_available?: boolean
}

interface MissingAndSubstitutionsProps {
  missingIngredients: MissingIngredient[]
  substitutions: SubstitutionResult[] | undefined
  groceryList: GroceryList | undefined
}

const IMPORTANCE_LABEL: Record<Importance, string> = {
  critical: 'critical',
  important: 'important',
  optional: 'optional',
}

export function MissingAndSubstitutions({
  missingIngredients,
  substitutions,
  groceryList,
}: MissingAndSubstitutionsProps) {
  // Water and ice are tagged by the server and never shown as something to buy (lib/assumedAvailable).
  const missing = shoppable(missingIngredients)
  const sections = shoppableSections(groceryList?.sections ?? [])
  const disliked = useDislikedNames([
    ...missing.map((item) => item.name),
    ...sections.flatMap((section) => section.items.map((item) => item.name)),
  ])
  if (missing.length === 0 && sections.length === 0) return null
  // A lookup that found nothing has no suggestions to list: never a name with an empty list under it.
  const suggested = (substitutions ?? []).filter((sub) => sub.suggestions.length > 0)

  return (
    <div className="flex flex-col gap-6">
      {missing.length > 0 && (
        <div>
          <h3 className="text-heading text-ink-900">Missing</h3>
          <ul className="mt-2 flex flex-col gap-1">
            {missing.map((item) => (
              <li key={item.name} className="flex items-center justify-between gap-3 py-1">
                <span className="text-body-lg text-ink-900">
                  {item.name}
                  {disliked.has(item.name) && <DislikeMark />}
                </span>
                <span className="text-label text-steel-400">
                  {IMPORTANCE_LABEL[item.importance]}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {suggested.length > 0 && (
        <div>
          <h3 className="text-heading text-ink-900">Substitutions the engine found</h3>
          <div className="mt-2 flex flex-col gap-3">
            {suggested.map((sub) => (
              <div key={sub.ingredient} className="rounded-sm bg-paper-1 p-3">
                <p className="text-body-lg font-medium text-ink-900">{sub.ingredient}</p>
                <ul className="mt-1 flex flex-col gap-1">
                  {sub.suggestions.map((suggestion) => (
                    <li key={suggestion.substitute} className="text-body text-ink-600">
                      {suggestion.substitute} — {suggestion.ratio}, {suggestion.flavor_impact}{' '}
                      flavor impact
                      {suggestion.notes ? ` (${suggestion.notes})` : ''}
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        </div>
      )}

      {sections.length > 0 && (
        <div>
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h3 className="text-heading text-ink-900">Grocery list</h3>
            <Link to="/grocery-list" className="text-label underline hover:text-ink-600">
              Open the full grocery list
            </Link>
          </div>
          <div className="mt-2 flex flex-col gap-4">
            {sections.map((section) => (
              <div key={section.section}>
                <p className="text-label font-medium uppercase text-steel-400">{section.section}</p>
                <ul className="mt-1 flex flex-col gap-1">
                  {section.items.map((item) => (
                    <li key={item.name} className="py-1">
                      <div className="flex items-center justify-between gap-3">
                        <span className="text-body-lg text-ink-900">
                          {item.name}
                          {disliked.has(item.name) && <DislikeMark />}
                        </span>
                        <span className="text-label text-steel-400">
                          {IMPORTANCE_LABEL[item.importance]}
                        </span>
                      </div>
                      {/* Staple flag: the backend's own real verify_note
                          text, never a paraphrase invented here. */}
                      {item.is_staple && item.verify_note && (
                        <p className="mt-1 text-label text-signal-info">{item.verify_note}</p>
                      )}
                      {item.covered_note && (
                        <p className="mt-1 text-label text-signal-info">{item.covered_note}</p>
                      )}
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}
