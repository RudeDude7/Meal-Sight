import type { CookedRecord } from '@/lib/planState'

/** What a cook took off the pantry, said from the receipt: nothing at all is said as plainly as something. */
export function cameOffSentence(taken: number, skipped: number): string {
  return taken === 0
    ? 'Nothing came off your pantry: it held none of this meal’s ingredients.'
    : `${taken} ${taken === 1 ? 'ingredient' : 'ingredients'} came off your pantry${skipped > 0 ? ' (the rest are listed below)' : ''}.`
}

/**
 * What cooking a day did, said from what actually happened: what came off the pantry (the receipt), and what the
 * day was missing, which was not used from stock and not bought, so it is still on the shopping list. A record
 * with no receipt (an older plan) says only that the meal was logged.
 */
export function cookedSentence(cooked: CookedRecord | undefined, stillNeeded: string[]): string {
  const rated = cooked?.rating ? `, rated ${cooked.rating}/5` : ''
  const owed =
    stillNeeded.length > 0
      ? ` ${stillNeeded.length === 1 ? '1 item' : `${stillNeeded.length} items`} it was missing (${stillNeeded.join(', ')}) ${stillNeeded.length === 1 ? 'was' : 'were'} not bought and ${stillNeeded.length === 1 ? 'is' : 'are'} still on the shopping list.`
      : ' It is no longer on the shopping list.'
  if (cooked?.replayed) {
    return `Already cooked and logged earlier${rated}. Nothing more was taken off your pantry.${owed}`
  }
  if (!cooked?.receipt) return `Logged${rated}.${stillNeeded.length > 0 ? owed : ''}`
  const came = cameOffSentence(cooked.receipt.deducted.length, cooked.receipt.skipped.length)
  return `Logged${rated}. ${came}${owed}`
}
