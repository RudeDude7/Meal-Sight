/**
 * Small, safe access to browser storage, for everything that should survive leaving a page and coming back.
 *
 * Two areas, chosen by how long the thing is worth keeping:
 *  - 'local' (localStorage): survives a reload AND a browser restart. For work that is expensive to redo (a
 *    finished recommendation) or that the user typed and would be annoyed to retype (a half-written request).
 *  - 'session' (sessionStorage): survives navigation and a reload, but not closing the tab. For cheap-to-redo
 *    state the user still expects to find where they left it (a History tab, a half-filled form, a scroll position).
 * Nothing transient (an open disclosure, a hover, a selection) is kept.
 *
 * Storage can be blocked (a privacy mode, an embedded browser), unavailable (server rendering, tests) or full.
 * Every function here swallows those and says what happened, so a caller never needs its own try/catch and the app
 * works with storage switched off: reads give null, writes give 'unavailable' or 'full', and nothing throws.
 */

export type StorageArea = 'local' | 'session'

export type WriteOutcome = 'ok' | 'full' | 'unavailable'

function area(which: StorageArea): Storage | null {
  try {
    const found = which === 'local' ? window.localStorage : window.sessionStorage
    return found ?? null
  } catch {
    return null
  }
}

/** The stored value parsed and checked, or null: nothing there, unreadable, or not a shape `check` accepts. */
export function readJson<T>(
  key: string,
  which: StorageArea,
  check: (value: unknown) => T | null,
): T | null {
  try {
    const raw = area(which)?.getItem(key)
    return raw ? check(JSON.parse(raw)) : null
  } catch {
    return null
  }
}

/** Writes `value` as JSON. A full quota is reported, not thrown, so the caller can say the work will not survive. */
export function writeJson(key: string, value: unknown, which: StorageArea): WriteOutcome {
  const store = area(which)
  if (!store) return 'unavailable'
  try {
    store.setItem(key, JSON.stringify(value))
    return 'ok'
  } catch (err) {
    const quota =
      err instanceof DOMException &&
      (err.name === 'QuotaExceededError' || err.name === 'NS_ERROR_DOM_QUOTA_REACHED')
    return quota ? 'full' : 'unavailable'
  }
}

export function removeKey(key: string, which: StorageArea): void {
  try {
    area(which)?.removeItem(key)
  } catch {
    // nothing to remove from
  }
}

/** Whether this browser lets the app keep anything at all (false when storage is blocked). */
export function storageWorks(which: StorageArea): boolean {
  const store = area(which)
  if (!store) return false
  try {
    const probe = '__mealsight_probe__'
    store.setItem(probe, '1')
    store.removeItem(probe)
    return true
  } catch {
    return false
  }
}

export const isObject = (v: unknown): v is Record<string, unknown> =>
  v !== null && typeof v === 'object' && !Array.isArray(v)
