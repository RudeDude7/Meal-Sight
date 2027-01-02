import { figure } from '@/lib/nutritionFigure'
import { Stamp } from '@/components/primitives/Stamp'
import type { NutritionResult } from '@/types/recipe'

// Mirrors mealsight/recipe_engine/nutrition.py's own
// MIN_COVERAGE_PCT_FOR_TAGS (80.0) exactly — the same boundary the
// backend itself uses to decide whether coverage_note reads as "all
// ingredients" or "totals likely understate the real values", and
// whether dietary tags get suppressed at all.
const MIN_COVERAGE_PCT_FOR_TAGS = 80.0

interface NutritionPanelProps {
  nutrition: NutritionResult
}

/**
 * PARTIAL/CAVEAT state pattern: signal-info, a small Stamp, explicitly
 * never styled as an error or a warning — the product's own character
 * is refusing to present incomplete nutrition data as if it were
 * complete, not alarming anyone about it. Below MIN_COVERAGE_PCT_FOR_
 * TAGS this renders the Stamp plus the backend's own real coverage_note
 * text (never an invented caveat) stated plainly, same size as
 * everything else here — not small print.
 */
export function NutritionPanel({ nutrition }: NutritionPanelProps) {
  if (nutrition.withheld) {
    // No figures at all: the backend's own sentence says which ingredients could not be measured.
    return (
      <div className="flex flex-col gap-3" data-testid="nutrition-withheld">
        <div className="flex items-center gap-3">
          <h3 className="text-heading text-ink-900">Nutrition (per serving)</h3>
          <Stamp signal="info">no figure</Stamp>
        </div>
        <p className="text-body-lg text-signal-info">{nutrition.coverage_note}</p>
      </div>
    )
  }
  const isPartial = nutrition.coverage_pct <= MIN_COVERAGE_PCT_FOR_TAGS
  // Computed from only some of the ingredients: a floor, not an estimate, so every figure reads "at least".
  const isFloor = nutrition.lower_bound ?? nutrition.coverage_pct < 100
  // Some line was counted at a typical size (one onion, a cup of chopped carrot): an estimate, said in the figure.
  const isEstimate = nutrition.estimated === true
  // One hedge per figure, never two stacked ("at least about 187"): a floor says the most, and the typical-size
  // estimate has its own stamp above.
  const qualifier = isFloor ? 'at least' : isEstimate ? 'about' : ''

  return (
    <div className="flex flex-col gap-3">
      <div className="flex items-center gap-3">
        <h3 className="text-heading text-ink-900">Nutrition (per serving)</h3>
        {isPartial && <Stamp signal="info">partial nutrition data</Stamp>}
        {!isPartial && isFloor && <Stamp signal="info">at least</Stamp>}
        {isEstimate && <Stamp signal="info">from typical sizes</Stamp>}
      </div>

      {isPartial && (
        <p className="text-body-lg text-signal-info">
          {nutrition.coverage_note} ({nutrition.coverage_pct}% of ingredients covered)
        </p>
      )}

      <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3">
        {(
          [
            ['Calories', figure(nutrition.calories, 0)],
            ['Protein', figure(nutrition.protein_g, 1, 'g')],
            ['Carbs', figure(nutrition.carbs_g, 1, 'g')],
            ['Fat', figure(nutrition.fat_g, 1, 'g')],
            ['Fiber', figure(nutrition.fiber_g, 1, 'g')],
            ['Sodium', figure(nutrition.sodium_mg, 0, 'mg')],
          ] as const
        ).map(([label, value]) => (
          <div key={label} className="rounded-sm bg-paper-1 p-3">
            <dt className="text-label text-steel-400">{label}</dt>
            <dd className="mt-1 font-mono text-heading text-ink-900">
              {qualifier !== '' && (
                <span
                  className="mr-1 block font-sans text-label text-steel-400 sm:inline"
                  data-testid="at-least"
                >
                  {qualifier}
                </span>
              )}
              {value}
            </dd>
          </div>
        ))}
      </dl>

      {!isPartial && <p className="text-label text-steel-400">{nutrition.coverage_note}</p>}

      {nutrition.tags.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {nutrition.tags.map((tag) => (
            <span key={tag} className="rounded-sm bg-paper-1 px-2 py-1 text-label text-ink-600">
              {tag}
            </span>
          ))}
        </div>
      )}
    </div>
  )
}
