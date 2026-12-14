/**
 * The per-browser profile. The backend has one shared profile and no users, so a visitor's own preferences live
 * here (localStorage) and travel with each recommendation request, where the server lays them over its own
 * profile for that request only. Nothing is sent anywhere else, and nothing is written to the server profile.
 *
 * Only fields the backend actually reads are here (mealsight/user_intelligence/client_profile.py rejects any
 * other): cooking_skill and budget_sensitivity are deliberately absent because nothing reads them.
 */

export const PROFILE_STORAGE_KEY = 'mealsight.profile.v1'
export const ONBOARDING_STORAGE_KEY = 'mealsight.onboarding.v1'

/** Restrictions the backend can act on (tag filter or ingredient check). The nutritional ones (low-carb, keto,
 *  low-sodium, low-fat, paleo) are left out: the backend discloses them as unenforced, so offering them as a
 *  setting would promise something it does not do. halal and kosher are partial and labelled so. */
export const RESTRICTION_OPTIONS = [
  { value: 'vegetarian', label: 'Vegetarian', dot: 'bg-diet-vegetarian' },
  { value: 'vegan', label: 'Vegan', dot: 'bg-diet-vegan' },
  { value: 'pescatarian', label: 'Pescatarian', dot: 'bg-diet-fish' },
  { value: 'dairy-free', label: 'Dairy-free', dot: 'bg-diet-dairyfree' },
  { value: 'gluten-free', label: 'Gluten-free', dot: 'bg-diet-glutenfree' },
  { value: 'nut-free', label: 'Nut-free', dot: 'bg-diet-nutfree' },
  { value: 'peanut-free', label: 'Peanut-free', dot: null },
  { value: 'shellfish-free', label: 'Shellfish-free', dot: null },
  { value: 'soy-free', label: 'Soy-free', dot: null },
  { value: 'egg-free', label: 'Egg-free', dot: null },
  { value: 'halal', label: 'Halal (pork and alcohol only)', dot: null },
  { value: 'kosher', label: 'Kosher (pork, shellfish, meat with dairy only)', dot: null },
] as const

/** The cuisines the recipe corpus has, named the way people say them; the backend maps them to corpus labels
 *  ("Indian" is stored as "India"). */
export const CUISINE_OPTIONS = [
  'American',
  'British',
  'Canadian',
  'Chinese',
  'Dutch',
  'Egyptian',
  'French',
  'Greek',
  'Indian',
  'Irish',
  'Italian',
  'Jamaican',
  'Japanese',
  'Kenyan',
  'Malaysian',
  'Mexican',
  'Moroccan',
  'Polish',
  'Russian',
  'Spanish',
  'Thai',
  'Tunisian',
  'Turkish',
  'Vietnamese',
] as const

export interface BrowserProfile {
  dietary_restrictions: string[]
  disliked_ingredients: string[]
  household_size: number | null
  preferred_cook_time_minutes: number | null
  protein_preference: string | null
  favourite_cuisines: string[]
}

/** 'unseen' = first visit (show onboarding); 'done' = finished or skipped (never shown again unprompted). */
export type OnboardingStatus = 'unseen' | 'done'

export const EMPTY_PROFILE: BrowserProfile = {
  dietary_restrictions: [],
  disliked_ingredients: [],
  household_size: null,
  preferred_cook_time_minutes: null,
  protein_preference: null,
  favourite_cuisines: [],
}

const MAX_ITEMS = 30
const MAX_LENGTH = 60

function cleanStrings(value: unknown, allowed?: readonly string[]): string[] {
  if (!Array.isArray(value)) return []
  const out: string[] = []
  for (const raw of value) {
    if (typeof raw !== 'string') continue
    const item = raw.trim().replace(/\s+/g, ' ').slice(0, MAX_LENGTH)
    if (!item || out.some((existing) => existing.toLowerCase() === item.toLowerCase())) continue
    if (allowed && !allowed.includes(item)) continue
    out.push(item)
    if (out.length >= MAX_ITEMS) break
  }
  return out
}

function cleanInt(value: unknown, min: number, max: number): number | null {
  if (typeof value !== 'number' || !Number.isFinite(value)) return null
  const whole = Math.round(value)
  return whole >= min && whole <= max ? whole : null
}

/** Turns anything read from storage (or typed in) into a profile the backend will accept: unknown restriction
 *  names, wrong types and out-of-range numbers are dropped here, so a hand-edited or stale entry can never make
 *  every recommendation request fail. */
export function sanitizeProfile(value: unknown): BrowserProfile {
  if (value === null || typeof value !== 'object') return { ...EMPTY_PROFILE }
  const v = value as Record<string, unknown>
  const protein = typeof v.protein_preference === 'string' ? v.protein_preference.trim() : ''
  return {
    dietary_restrictions: cleanStrings(
      v.dietary_restrictions,
      RESTRICTION_OPTIONS.map((o) => o.value),
    ),
    disliked_ingredients: cleanStrings(v.disliked_ingredients),
    household_size: cleanInt(v.household_size, 1, 12),
    preferred_cook_time_minutes: cleanInt(v.preferred_cook_time_minutes, 5, 480),
    protein_preference: protein ? protein.slice(0, MAX_LENGTH) : null,
    favourite_cuisines: cleanStrings(v.favourite_cuisines, CUISINE_OPTIONS),
  }
}

export function isProfileEmpty(profile: BrowserProfile): boolean {
  return (
    profile.dietary_restrictions.length === 0 &&
    profile.disliked_ingredients.length === 0 &&
    profile.household_size === null &&
    profile.preferred_cook_time_minutes === null &&
    profile.protein_preference === null &&
    profile.favourite_cuisines.length === 0
  )
}

// localStorage can throw (private windows, blocked site data) or be absent; every access is guarded and the
// app simply behaves as if nothing is stored.
function storage(): Storage | null {
  try {
    return typeof localStorage === 'undefined' ? null : localStorage
  } catch {
    return null
  }
}

export function loadProfile(): BrowserProfile {
  try {
    const raw = storage()?.getItem(PROFILE_STORAGE_KEY)
    return raw ? sanitizeProfile(JSON.parse(raw)) : { ...EMPTY_PROFILE }
  } catch {
    return { ...EMPTY_PROFILE }
  }
}

export function saveProfile(profile: BrowserProfile): void {
  try {
    const clean = sanitizeProfile(profile)
    if (isProfileEmpty(clean)) storage()?.removeItem(PROFILE_STORAGE_KEY)
    else storage()?.setItem(PROFILE_STORAGE_KEY, JSON.stringify(clean))
  } catch {
    // storage unavailable: the profile just does not persist
  }
}

export function loadOnboardingStatus(): OnboardingStatus {
  try {
    return storage()?.getItem(ONBOARDING_STORAGE_KEY) === 'done' ? 'done' : 'unseen'
  } catch {
    return 'unseen'
  }
}

export function saveOnboardingStatus(status: OnboardingStatus): void {
  try {
    if (status === 'done') storage()?.setItem(ONBOARDING_STORAGE_KEY, 'done')
    else storage()?.removeItem(ONBOARDING_STORAGE_KEY)
  } catch {
    // see above
  }
}

/** Removes everything this browser stored: the profile and the "already onboarded" mark, so the flow starts over. */
export function clearStoredProfile(): void {
  try {
    storage()?.removeItem(PROFILE_STORAGE_KEY)
    storage()?.removeItem(ONBOARDING_STORAGE_KEY)
  } catch {
    // see above
  }
}

/** The value of the request's `profile` form field, or null when there is nothing to send (then the field is
 *  omitted and the server behaves exactly as it did before this existed). Empty fields are left out. */
export function profileToRequestField(profile: BrowserProfile): string | null {
  const clean = sanitizeProfile(profile)
  if (isProfileEmpty(clean)) return null
  const body: Record<string, unknown> = {}
  if (clean.dietary_restrictions.length) body.dietary_restrictions = clean.dietary_restrictions
  if (clean.disliked_ingredients.length) body.disliked_ingredients = clean.disliked_ingredients
  if (clean.household_size !== null) body.household_size = clean.household_size
  if (clean.preferred_cook_time_minutes !== null)
    body.preferred_cook_time_minutes = clean.preferred_cook_time_minutes
  if (clean.protein_preference !== null) body.protein_preference = clean.protein_preference
  if (clean.favourite_cuisines.length) body.favourite_cuisines = clean.favourite_cuisines
  return JSON.stringify(body)
}

/** The one line about where this lives and what is sent, shown wherever the profile is collected or edited. */
export const PRIVACY_LINE =
  'Saved in this browser only; sent to the server only with recommendation requests. No analytics, no third parties.'

/** Said where a plan is confirmed and on the Grocery page: the one list is the shared one. */
export const PLAN_SHARED_LINE =
  'The Grocery list is shared with everyone using this demo, so confirming a plan replaces it for them too.'

/** Said wherever the profile is collected: the profile is private to the browser, the rest is not. */
export const SHARED_DATA_LINE =
  'Your pantry, meal history and grocery list are shared with everyone using this demo.'
