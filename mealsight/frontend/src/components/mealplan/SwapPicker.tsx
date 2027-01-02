import { useEffect, useMemo, useState } from 'react'

import { Button } from '@/components/primitives/Button'
import { Stamp } from '@/components/primitives/Stamp'
import { Well } from '@/components/primitives/Well'
import { foldForSearch } from '@/lib/foldAccents'
import type { PlanOption, PlanOptionsResponse } from '@/types/mealPlan'

interface SwapPickerProps {
  /** The day being changed, as the card shows it ("Mon Dec 14"). */
  dayLabel: string
  /** Fetches every recipe eligible for this day. Called once, when the picker opens. */
  load: () => Promise<PlanOptionsResponse>
  /** The user chose one. */
  onPick: (option: PlanOption) => void
  onClose: () => void
  /** A choice is being applied: the list waits. */
  busy: boolean
}

const matches = (option: PlanOption, needle: string): boolean =>
  [option.name, option.cuisine ?? '', option.protein_type ?? ''].some((text) =>
    foldForSearch(text).includes(needle),
  )

function OptionRow({
  option,
  onPick,
  busy,
}: {
  option: PlanOption
  onPick: () => void
  busy: boolean
}) {
  return (
    <li className="flex flex-wrap items-center justify-between gap-2 py-2">
      <div>
        <p className="text-body-lg text-ink-900">{option.name}</p>
        <p className="text-label text-steel-400">
          {option.cuisine ?? 'cuisine unknown'}
          {option.cook_time_minutes ? ` · ${option.cook_time_minutes} min` : ''} ·{' '}
          {Math.round(option.match_score * 100)}% of the ingredients on hand
        </p>
      </div>
      <div className="flex items-center gap-2">
        {option.can_cook ? (
          <Stamp signal="active">can cook</Stamp>
        ) : (
          <Stamp signal="negative">{`${option.missing_count} to buy`}</Stamp>
        )}
        <Button variant="secondary" onClick={onPick} disabled={busy}>
          Choose
        </Button>
      </div>
    </li>
  )
}

/**
 * A day's swap control: the recipes that are eligible for the day, to choose from. Eligible means the plan's own
 * settings hold (dietary restrictions, cook time, avoided ingredients) and the recipe is not already in the plan;
 * the ones cookable from the pantry come first. A filter box narrows the list that is shown. It is not a search:
 * nothing outside the eligible list can be typed into existence, so a word with no match shows an empty list
 * and says what the list is.
 */
export function SwapPicker({ dayLabel, load, onPick, onClose, busy }: SwapPickerProps) {
  const [data, setData] = useState<PlanOptionsResponse | null>(null)
  const [failed, setFailed] = useState(false)
  const [filter, setFilter] = useState('')

  useEffect(() => {
    let live = true
    load()
      .then((result) => live && setData(result))
      .catch(() => live && setFailed(true))
    return () => {
      live = false
    }
    // The list is fetched once per opening; `load` changes identity with the plan and must not refetch it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const needle = foldForSearch(filter.trim())
  const shown = useMemo(
    () => (data ? data.options.filter((o) => !needle || matches(o, needle)) : []),
    [data, needle],
  )
  const cookable = shown.filter((o) => o.can_cook)
  const shopping = shown.filter((o) => !o.can_cook)

  return (
    <div className="mt-3" data-testid="swap-picker">
      <Well className="flex flex-col gap-3 p-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h4 className="text-heading text-ink-900">Choose a recipe for {dayLabel}</h4>
          <Button variant="ghost" onClick={onClose}>
            Close
          </Button>
        </div>

        {!data && !failed && <p className="text-body-lg text-steel-400">Finding recipes…</p>}
        {failed && (
          <p role="alert" className="text-body-lg text-signal-negative">
            Could not load the recipes for this day.
          </p>
        )}

        {data && data.options.length === 0 && (
          <p className="text-body-lg text-ink-600" data-testid="picker-empty">
            No other recipe fits this day with your settings. Loosen the restrictions or the time
            limit above, or remove the day.
          </p>
        )}

        {data && data.options.length > 0 && (
          <>
            <label className="flex flex-col gap-1">
              <span className="text-label text-ink-600">
                {data.options.length} recipe{data.options.length === 1 ? '' : 's'} fit your settings
                ({data.options.filter((o) => o.can_cook).length} you can cook now). Filter the list:
              </span>
              <input
                type="text"
                value={filter}
                onChange={(event) => setFilter(event.target.value)}
                placeholder="e.g. pasta, Thai, chicken"
                aria-label="Filter recipes"
                className="rounded-sm border border-ink-900/10 bg-paper-raised px-3 py-2 text-body-lg text-ink-900"
              />
            </label>

            <div className="max-h-96 overflow-y-auto pr-1">
              {shown.length === 0 && (
                <p className="py-2 text-body-lg text-ink-600" data-testid="picker-no-match">
                  None of the {data.options.length} eligible recipes match “{filter}”. This is a
                  filter on the list above, not a search of every recipe.
                </p>
              )}
              {cookable.length > 0 && (
                <section aria-label="Can cook now">
                  <h5 className="text-label text-ink-600">Can cook now ({cookable.length})</h5>
                  <ul className="divide-y divide-ink-900/10">
                    {cookable.map((o) => (
                      <OptionRow
                        key={o.recipe_id}
                        option={o}
                        busy={busy}
                        onPick={() => onPick(o)}
                      />
                    ))}
                  </ul>
                </section>
              )}
              {shopping.length > 0 && (
                <section aria-label="Needs shopping" className={cookable.length > 0 ? 'mt-3' : ''}>
                  <h5 className="text-label text-ink-600">Needs shopping ({shopping.length})</h5>
                  <ul className="divide-y divide-ink-900/10">
                    {shopping.map((o) => (
                      <OptionRow
                        key={o.recipe_id}
                        option={o}
                        busy={busy}
                        onPick={() => onPick(o)}
                      />
                    ))}
                  </ul>
                </section>
              )}
            </div>
          </>
        )}
      </Well>
    </div>
  )
}
