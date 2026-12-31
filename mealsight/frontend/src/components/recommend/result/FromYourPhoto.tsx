import { Link } from 'react-router-dom'

import { Ticket } from '@/components/primitives/Ticket'
import { describePantryUpdate } from '@/lib/pantryNotice'
import { amountText } from '@/lib/plurals'
import { showCupboardPrompt } from '@/lib/thinPhoto'
import type { PantryUpdateSummary, RecommendationResult } from '@/types/recommendation'

const amount = (
  quantity: number | null | undefined,
  unit: string | null | undefined,
  text?: string | null,
): string => {
  if (text) return text
  if (quantity === null || quantity === undefined) return 'amount not read'
  return amountText(quantity, unit)
}

function heldBefore(update: PantryUpdateSummary): string | null {
  const before = update.pantry_before_count
  if (before === null || before === undefined) return null
  if (before === 0) return 'Your pantry was empty before this photo.'
  return `Your pantry held ${before} ${before === 1 ? 'item' : 'items'} before this photo.`
}

/**
 * What a photo did to the pantry, said where the person is standing and not behind a link: what the pantry held
 * before, how many items the model read, and every item it added or changed (the model misses some and
 * miscounts others, and none of that is visible unless it is listed). After a photo that left little cookable
 * into a small pantry it also says why, and what opens more up.
 */
export function FromYourPhoto({ result }: { result: RecommendationResult }) {
  const update = result.pantry_update
  const text = describePantryUpdate(update)
  if (!update || !text) return null
  const added = update.added ?? []
  const updated = update.updated ?? []
  const before = heldBefore(update)
  const identified = update.identified_count
  return (
    <div data-testid="pantry-update-notice">
      <Ticket padding="compact" className="border-signal-info">
        <h3 className="text-heading text-ink-900">From your photo</h3>
        <p className="mt-1 text-body-lg text-ink-900" data-testid="photo-summary">
          {before ? `${before} ` : ''}
          {`The photo was read as ${identified} ${identified === 1 ? 'item' : 'items'}. ${text}`}
        </p>
        {added.length > 0 && (
          <div className="mt-3" data-testid="photo-added">
            <p className="text-label font-medium text-ink-600">Added</p>
            <ul className="mt-1 grid grid-cols-1 gap-x-6 gap-y-1 sm:grid-cols-2">
              {added.map((item) => (
                <li
                  key={item.name}
                  className="flex justify-between gap-3 text-body-lg text-ink-900"
                >
                  <span>{item.name}</span>
                  <span className="text-label text-steel-400">
                    {amount(item.quantity, item.unit, item.text)}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        )}
        {updated.length > 0 && (
          <div className="mt-3" data-testid="photo-updated">
            <p className="text-label font-medium text-ink-600">Already in your pantry</p>
            <ul className="mt-1 flex flex-col gap-1">
              {updated.map((item) => (
                <li
                  key={item.name}
                  className="flex justify-between gap-3 text-body-lg text-ink-900"
                >
                  <span>{item.name}</span>
                  <span className="text-label text-steel-400">
                    {amount(item.before, item.unit, item.before_text)} →{' '}
                    {amount(item.after, item.unit, item.after_text)}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        )}
        {showCupboardPrompt(result) && (
          <p className="mt-3 text-body-lg text-ink-900" data-testid="cupboard-prompt">
            A fridge shelf alone rarely covers a whole recipe. Photograph your cupboard too, or add
            what you keep in it (oil, rice, pasta, flour, tins, spices) on the Pantry page, and far
            more will open up.
          </p>
        )}
        <p className="mt-3 text-label text-ink-600">
          The photo reading can be wrong, so check it and correct anything it got wrong.{' '}
          <Link
            to="/pantry"
            className="inline-block rounded-sm border border-ink-900 px-3 py-1 font-medium text-ink-900 hover:bg-paper-1"
            data-testid="photo-pantry-link"
          >
            Review it on the Pantry page
          </Link>
        </p>
      </Ticket>
    </div>
  )
}
