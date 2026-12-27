import { isObject, readJson, writeJson } from '@/lib/persist'
import type { CookResponse } from '@/types/cook'

/** What the recipe page has cooked (or is about to), one entry per recipe, in this browser. */
export const RECIPE_COOK_KEY = 'mealsight.recipe.cook.v1'

/**
 * How long an entry is kept. Inside it a reload shows the meal as logged instead of offering to cook it again; past
 * it the next visit starts a new cook. Someone who really does cook the same dish tomorrow is not blocked, and
 * "Cook it again" starts a new one at any time.
 */
export const RECIPE_COOK_KEEP_HOURS = 24

export interface CookEntry {
  /** The idempotency key every attempt on this cook sends. Stable across reloads, so a repeat is a replay. */
  key: string
  /** When the entry was made (ISO). */
  at: string
  /** The receipt, once the meal was logged: so the page shows it again and never offers the same cook twice. */
  receipt?: CookResponse
}

type Entries = Record<string, CookEntry>

function check(value: unknown): Entries | null {
  if (!isObject(value) || value.version !== 1 || !isObject(value.entries)) return null
  const out: Entries = {}
  for (const [recipeId, raw] of Object.entries(value.entries)) {
    if (!isObject(raw) || typeof raw.key !== 'string' || typeof raw.at !== 'string') continue
    out[recipeId] = {
      key: raw.key,
      at: raw.at,
      ...(isObject(raw.receipt) ? { receipt: raw.receipt as unknown as CookResponse } : {}),
    }
  }
  return out
}

function newKey(recipeId: string): string {
  const unique =
    typeof crypto !== 'undefined' && 'randomUUID' in crypto
      ? crypto.randomUUID()
      : `${Date.now()}-${Math.random().toString(16).slice(2)}`
  return `recipe-page:${recipeId}:${unique}`
}

function fresh(entry: CookEntry, now: number): boolean {
  const made = Date.parse(entry.at)
  return Number.isFinite(made) && now - made < RECIPE_COOK_KEEP_HOURS * 3_600_000
}

function load(now: number): Entries {
  const stored = readJson(RECIPE_COOK_KEY, 'local', check) ?? {}
  return Object.fromEntries(Object.entries(stored).filter(([, entry]) => fresh(entry, now)))
}

function save(entries: Entries): void {
  writeJson(RECIPE_COOK_KEY, { version: 1, entries }, 'local')
}

/**
 * The entry for this recipe: the one already kept (so a reload sends the same key and shows the same receipt), or
 * a new one, kept at once (so even a request whose answer never arrived is retried under its own key).
 */
export function cookEntryFor(recipeId: string, now = Date.now()): CookEntry {
  const entries = load(now)
  const found = entries[recipeId]
  if (found) return found
  const made: CookEntry = { key: newKey(recipeId), at: new Date(now).toISOString() }
  save({ ...entries, [recipeId]: made })
  return made
}

/** Keeps the receipt with the entry, so the page can say the meal was logged after a reload. */
export function rememberReceipt(
  recipeId: string,
  entry: CookEntry,
  receipt: CookResponse,
  now = Date.now(),
): CookEntry {
  const next: CookEntry = { ...entry, receipt }
  save({ ...load(now), [recipeId]: next })
  return next
}

/** Starts a new cook of this recipe on purpose: a new key, and the old receipt is let go. */
export function startAnotherCook(recipeId: string, now = Date.now()): CookEntry {
  const made: CookEntry = { key: newKey(recipeId), at: new Date(now).toISOString() }
  save({ ...load(now), [recipeId]: made })
  return made
}
