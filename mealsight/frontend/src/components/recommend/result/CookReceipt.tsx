import { SetSizeInline } from '@/components/recommend/result/SetSizeInline'
import { deductedLine, notDeductedLine } from '@/lib/cookDisplay'
import type { DeductedIngredient, SkippedIngredient } from '@/types/cook'

/**
 * What cooking did to the pantry: what came off (as "5 → 4 3/4"), and what was left alone and why. One component, so
 * a meal cooked from a recommendation and one cooked from the meal plan read the same.
 */
export function CookReceipt({
  deducted,
  skipped,
  error,
}: {
  deducted: DeductedIngredient[]
  skipped: SkippedIngredient[]
  /** The pantry could not be fully updated; the meal itself was logged. */
  error?: string | null
}) {
  const notDeducted = skipped.flatMap((item) => {
    const line = notDeductedLine(item)
    return line ? [{ line, item }] : []
  })
  return (
    <>
      {deducted.length > 0 && (
        <div data-testid="cook-receipt">
          <p className="text-label font-medium text-ink-600">Pantry updated</p>
          <ul className="mt-1 flex flex-col gap-1">
            {deducted.map((item) => (
              <li key={item.name} className="text-body-lg text-ink-900">
                {deductedLine(item)}
              </li>
            ))}
          </ul>
        </div>
      )}
      {notDeducted.length > 0 && (
        <div>
          <p className="text-label font-medium text-ink-600">Not taken off your pantry</p>
          <ul className="mt-1 flex flex-col gap-1">
            {notDeducted.map(({ line, item }) => (
              <li key={line} className="text-label text-signal-info">
                {line}
                {item.pantry_item_id !== undefined && <SetSizeInline item={item} />}
              </li>
            ))}
          </ul>
        </div>
      )}
      {error && <p className="text-label text-signal-info">Pantry wasn't fully updated: {error}</p>}
    </>
  )
}
