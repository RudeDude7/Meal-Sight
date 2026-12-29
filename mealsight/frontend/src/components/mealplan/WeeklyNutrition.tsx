import { Stamp } from '@/components/primitives/Stamp'
import { formatDay } from '@/lib/planDates'
import type { MealPlanNutritionSummary } from '@/types/mealPlan'

const ROWS: { label: string; total: keyof MealPlanNutritionSummary; key: string; unit: string }[] =
  [
    { label: 'Calories', total: 'total_calories', key: 'calories', unit: '' },
    { label: 'Protein', total: 'total_protein_g', key: 'protein_g', unit: 'g' },
    { label: 'Carbs', total: 'total_carbs_g', key: 'carbs_g', unit: 'g' },
    { label: 'Fat', total: 'total_fat_g', key: 'fat_g', unit: 'g' },
    { label: 'Fiber', total: 'total_fiber_g', key: 'fiber_g', unit: 'g' },
    { label: 'Sodium', total: 'total_sodium_mg', key: 'sodium_mg', unit: 'mg' },
  ]

function Figures({
  values,
  prefix = '',
}: {
  values: (row: (typeof ROWS)[number]) => number
  prefix?: string
}) {
  return (
    <dl className="mt-2 grid grid-cols-2 gap-2 text-body-lg text-ink-900 sm:grid-cols-3">
      {ROWS.map((row) => (
        <div key={row.label}>
          <dt className="text-label text-steel-400">{row.label}</dt>
          <dd>
            {prefix}
            {values(row).toFixed(0)}
            {row.unit}
          </dd>
        </div>
      ))}
    </dl>
  )
}

/**
 * The week's nutrition, per person (one serving per eating day), graded by how much of it is actually known. A
 * leftover day is a second eating day of the same recipe. Complete data gives totals; partial data gives "at least"
 * figures and says so; poor data gives NO weekly figure, only the average of the days that are complete, labelled as
 * that. A plan stored before this carried coverage falls back to the old figures with their note.
 */
export function WeeklyNutrition({ summary }: { summary: MealPlanNutritionSummary }) {
  const confidence = summary.confidence
  const average = summary.average_per_complete_day ?? null
  const thin = (summary.days ?? []).filter((d) => d.coverage_pct === null || d.coverage_pct < 100)
  return (
    <div data-testid="weekly-nutrition">
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="text-heading text-ink-900">Weekly nutrition</h2>
        {confidence === 'partial' && <Stamp signal="info">at least</Stamp>}
        {confidence === 'poor' && <Stamp signal="negative">not enough data</Stamp>}
      </div>
      <p className="mt-1 text-label text-steel-400" data-testid="nutrition-note">
        {summary.coverage_note}
        {summary.eating_days !== undefined && summary.cooking_days !== undefined
          ? ` Per person, one serving each of ${summary.eating_days} eating ${summary.eating_days === 1 ? 'day' : 'days'} from ${summary.cooking_days} ${summary.cooking_days === 1 ? 'cook' : 'cooks'}.`
          : ''}
      </p>

      {(confidence === undefined || confidence === 'complete') && (
        <Figures values={(row) => Number(summary[row.total])} />
      )}
      {confidence === 'partial' && (
        <Figures values={(row) => Number(summary[row.total])} prefix="≥ " />
      )}
      {confidence === 'poor' && average && (
        <div data-testid="nutrition-average">
          <p className="mt-2 text-label text-ink-600">
            Average per day, over the {summary.complete_days} complete day
            {summary.complete_days === 1 ? '' : 's'} only:
          </p>
          <Figures values={(row) => average[row.key] ?? 0} />
        </div>
      )}

      {thin.length > 0 && (
        <details className="mt-2" data-testid="nutrition-thin-days">
          <summary className="cursor-pointer text-label text-steel-400">
            Which days are incomplete
          </summary>
          <ul className="mt-1 text-label text-ink-600">
            {thin.map((d) => (
              <li key={d.date}>
                {formatDay(d.date)} — {d.recipe_name}
                {d.leftover ? ' (leftovers)' : ''}:{' '}
                {d.withheld_reason
                  ? d.withheld_reason
                  : d.coverage_pct === null
                    ? 'no nutrition data'
                    : `${d.coverage_pct}% of ingredients have data`}
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  )
}
