import { Link } from 'react-router-dom'

import { CheckYouHave } from '@/components/recommend/result/CheckYouHave'
import { DislikeMark } from '@/components/common/DislikeMark'
import { Stamp } from '@/components/primitives/Stamp'
import { shoppableSections } from '@/lib/assumedAvailable'
import { Ticket } from '@/components/primitives/Ticket'
import { WhatIfExplorer } from '@/components/recommend/result/WhatIfExplorer'
import { useDislikedNames } from '@/lib/useDislikedNames'
import type { RecommendationResult } from '@/types/recommendation'

interface NoCookableResultProps {
  result: RecommendationResult
  /** Said above the what-if when the result is an earlier one and the pantry has moved on. */
  pantrySnapshotNote?: string | null
}

/**
 * NEGATIVE state pattern — the common case with a sparse pantry, and
 * the state a reviewer is most likely to actually see. Reads as the
 * system being honest about what it considered, not as a failure: a
 * signal-negative Stamp, the backend's own real explanation (reason.py
 * already names the closest candidate, its match score, and what to
 * relax directly inside that explanation string — see reason.py's own
 * _no_cookable_explanation/_no_candidates_explanation, both of which
 * end with concrete relax-this-constraint advice), plus the grocery
 * list generate_output already built for that closest candidate so
 * there's always a concrete next action, never a dead end.
 */
export function NoCookableResult({ result, pantrySnapshotNote = null }: NoCookableResultProps) {
  const listed = (result.grocery_list?.sections ?? []).flatMap((section) =>
    section.items.map((item) => item.name),
  )
  const disliked = useDislikedNames(listed)
  const explanation =
    result.top_recommendation?.explanation ??
    'Nothing in your pantry matched well enough this time.'

  const closest = result.closest_recipe
  // Nothing in the pantry at all is the reason, and the closest recipe's whole ingredient list is not a
  // what-if: the pantry is named, the list is tucked away, and the what-if (which can only say "unlocks none
  // on its own") is left out.
  const pantryEmpty = result.pantry_count === 0
  const itemCount = listed.length

  return (
    <Ticket>
      <div className="flex flex-col gap-4">
        <div>
          <Stamp signal="negative">{closest ? 'not cookable yet' : 'no match'}</Stamp>
        </div>
        {pantryEmpty && (
          <p className="text-body-lg text-ink-900" data-testid="empty-pantry-reason">
            Your pantry is empty, so nothing can be cooked from it yet. Photograph what you have, or
            add items on the{' '}
            <Link to="/pantry" className="underline hover:text-ink-600">
              Pantry page
            </Link>
            .
          </p>
        )}
        {closest && (
          <p className="text-body-lg text-ink-900" data-testid="closest-recipe">
            Closest recipe:{' '}
            <Link
              to={`/recipe/${encodeURIComponent(closest.recipe_id)}`}
              className="font-medium underline hover:text-ink-600"
              data-testid="closest-recipe-link"
            >
              {closest.name}
            </Link>
            {typeof closest.match_score === 'number' &&
              !pantryEmpty &&
              ` (${Math.round(closest.match_score * 100)}% of its ingredients on hand)`}
            .
          </p>
        )}
        {!pantryEmpty && <p className="text-body-lg text-ink-900">{explanation}</p>}
        <CheckYouHave names={result.assumed_staples ?? []} />

        {result.explore && !pantryEmpty && (
          <WhatIfExplorer explore={result.explore} snapshotNote={pantrySnapshotNote} />
        )}

        {result.grocery_list && (
          <details open={!pantryEmpty} data-testid="what-it-would-take">
            <summary className="cursor-pointer text-heading text-ink-900">
              {pantryEmpty
                ? `Everything ${closest?.name ?? 'it'} needs (${itemCount})`
                : 'What it would take'}
            </summary>
            <div className="mt-2 flex flex-col gap-4">
              {shoppableSections(result.grocery_list.sections).map((section) => (
                <div key={section.section}>
                  <p className="text-label font-medium uppercase text-steel-400">
                    {section.section}
                  </p>
                  <ul className="mt-1 flex flex-col gap-1">
                    {section.items.map((item) => (
                      <li key={item.name} className="py-1">
                        <div className="flex items-center justify-between gap-3">
                          <span className="text-body-lg text-ink-900">
                            {item.name}
                            {disliked.has(item.name) && <DislikeMark />}
                          </span>
                          <span className="text-label text-steel-400">{item.importance}</span>
                        </div>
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
          </details>
        )}
      </div>
    </Ticket>
  )
}
