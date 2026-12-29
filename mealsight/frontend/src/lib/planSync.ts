import { loadStoredPlan, saveStoredPlan, type PlanSlot, type StoredPlan } from '@/lib/planState'
import { listNames } from '@/lib/explore'

/**
 * Two tabs of the same browser share one stored plan, and the plan is held in each tab's page as well. A tab that was
 * left open and then used writes its OLD picture of the plan over what another tab did since: a cook the other tab
 * logged reads as "planned" again. This is the cheap guard for that, not a lock: localStorage has no compare-and-swap,
 * so two tabs writing in the same instant can still interleave, and nothing here reaches another browser or device (the
 * plan living only in the browser is KNOWN_ISSUES #23).
 *
 * A tab remembers what it last read from, or wrote to, each slot (`Known`). A write is refused when the slot no longer
 * holds that; a change by another tab is announced through the `storage` event; and a write that would change nothing
 * is not made at all, so merely opening a second tab does not look like an edit.
 */
export interface Known {
  /** The slot as this tab last saw it: null when it held no plan. */
  stored: StoredPlan | null
  /** What that was, without the parts that change on every write (see contentOf). */
  content: string
}

/** A canonical form: keys in order, so the same plan written by two tabs compares equal. */
function canonical(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(canonical)
  if (value !== null && typeof value === 'object')
    return Object.fromEntries(
      Object.entries(value as Record<string, unknown>)
        .filter(([, v]) => v !== undefined)
        .sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0))
        .map(([k, v]) => [k, canonical(v)]),
    )
  return value
}

/** What a stored plan says, without `savedAt` (it changes on every write and means nothing to anyone). */
export function contentOf(stored: Omit<StoredPlan, 'version'> | StoredPlan | null): string {
  if (stored === null) return ''
  const { savedAt: _savedAt, ...rest } = stored as StoredPlan
  void _savedAt
  const { version: _version, ...content } = rest
  void _version
  return JSON.stringify(canonical(content))
}

/** The slot as it is in storage right now. */
export function readSlot(slot: PlanSlot): Known {
  const stored = loadStoredPlan(slot)
  return { stored, content: contentOf(stored) }
}

export type SaveResult =
  | { kind: 'written' | 'same'; known: Known }
  /** The slot is not what this tab last saw: another tab (or the Grocery page) changed, replaced or removed it. */
  | { kind: 'conflict'; current: Known }

/**
 * Saves `next` to a slot unless it would overwrite something this tab has not seen. Refused: the slot differs from
 * `known` (changed, removed, or filled since). Skipped: it already holds exactly this. Otherwise written.
 */
export function saveGuarded(
  slot: PlanSlot,
  next: Omit<StoredPlan, 'version'>,
  known: Known,
): SaveResult {
  const current = readSlot(slot)
  if (current.content !== known.content) return { kind: 'conflict', current }
  const content = contentOf(next)
  if (current.content === content) return { kind: 'same', known: current }
  saveStoredPlan(next, slot)
  return { kind: 'written', known: readSlot(slot) }
}

/** The local state the page holds, the parts a conflict can cost. */
export type LocalPlan = Pick<StoredPlan, 'plan' | 'locks' | 'checked' | 'cooked'>

const plural = (n: number, one: string, many = `${one}s`): string => `${n} ${n === 1 ? one : many}`
const only = <T>(a: T[], b: T[]): T[] => a.filter((x) => !b.includes(x))

/**
 * What showing the other tab's plan would throw away: what this tab changed since it last agreed with storage, in
 * words a person can act on. Empty when this tab has changed nothing, so the button is obviously safe.
 */
export function describeLoss(synced: LocalPlan | null, local: LocalPlan): string[] {
  // This tab never saved a plan to the slot: whatever it holds was made here and is the whole loss.
  if (synced === null) return ['the plan you made here, which was not saved yet']
  const parts: string[] = []
  const locksSet = only(local.locks, synced.locks).length
  const locksOff = only(synced.locks, local.locks).length
  if (locksSet > 0) parts.push(`the ${plural(locksSet, 'lock')} you set here`)
  if (locksOff > 0) parts.push(`the ${plural(locksOff, 'lock')} you took off here`)
  const ticks =
    only(local.checked, synced.checked).length + only(synced.checked, local.checked).length
  if (ticks > 0) parts.push(`${plural(ticks, 'shopping-list tick')} you changed here`)
  const cooked = Object.keys(local.cooked).filter((day) => !(day in synced.cooked)).length
  if (cooked > 0)
    parts.push(
      `the cooked mark on the ${plural(cooked, 'day')} you cooked here (the meals stay in your history)`,
    )
  const key = (d: { state: string; recipe_id?: string | null }): string =>
    `${d.state}:${d.recipe_id ?? ''}`
  const before = new Map(synced.plan.days.map((d) => [d.day_index, key(d)]))
  const changed = local.plan.days.filter(
    (d) =>
      before.get(d.day_index) !== key(d) &&
      // a day cooked here is counted above, not as a plan change
      !(
        d.state === 'done' &&
        String(d.day_index) in local.cooked &&
        !(String(d.day_index) in synced.cooked)
      ),
  ).length
  if (changed > 0) parts.push(`${plural(changed, 'change')} to the days of the plan made here`)
  return parts
}

/** The banner's second sentence: what pressing "Show the current plan" costs this tab. */
export function lossSentence(parts: string[]): string {
  return parts.length === 0
    ? 'Nothing from this tab would be lost: you have not changed anything here since.'
    : `Showing the current plan will discard ${listNames(parts)}.`
}
