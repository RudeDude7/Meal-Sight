import type { BrowserProfile } from '@/lib/browserProfile'
import { isIsoDate } from '@/lib/planDates'
import type { MealPlanRequest, PlanDaySpec } from '@/types/mealPlan'

/** The meal plan form. Text where "blank" must be representable; lists where the user toggles from known options. */
export interface PlanSettings {
  days: string
  startDate: string
  servings: string
  maxCookTime: string
  /** Dietary restrictions for THIS plan. Pre-filled from the profile, changeable here without touching it. */
  restrictions: string[]
  /** Hard exclusions typed for this plan, comma separated. Never pre-filled: the profile has dislikes, not bans. */
  avoidText: string
  /** The profile's dislikes still switched on for this plan. Soft: skipped while enough other recipes remain. */
  dislikes: string[]
}

export const DEFAULT_SERVINGS = 2
export const DEFAULT_DAYS = 5
export const MAX_DAYS = 14

/** The form as it should open: everything the profile knows is filled in; the rest is the usual default. */
export function settingsFromProfile(profile: BrowserProfile, today: string): PlanSettings {
  return {
    days: String(DEFAULT_DAYS),
    startDate: today,
    servings: String(profile.household_size ?? DEFAULT_SERVINGS),
    maxCookTime: '',
    restrictions: [...profile.dietary_restrictions],
    avoidText: '',
    dislikes: [...profile.disliked_ingredients],
  }
}

/** Puts back only what comes from the profile, leaving the dates, days and typed fields as they are. */
export function resetToProfile(settings: PlanSettings, profile: BrowserProfile): PlanSettings {
  return {
    ...settings,
    servings: String(profile.household_size ?? DEFAULT_SERVINGS),
    restrictions: [...profile.dietary_restrictions],
    dislikes: [...profile.disliked_ingredients],
  }
}

export interface ProfileSources {
  /** Restrictions in this plan that the profile also has. */
  restrictionsFromProfile: string[]
  /** Restrictions added for this plan only. */
  restrictionsAdded: string[]
  /** Profile restrictions switched off for this plan only. */
  restrictionsDropped: string[]
  dislikesDropped: string[]
  /** True when servings is exactly the profile's household size. */
  servingsFromProfile: boolean
  /** True when anything here differs from the profile (so "reset" has something to do). */
  overridden: boolean
}

/** Where each value came from, so the form can say so: from the profile, or changed for this plan only. */
export function profileSources(settings: PlanSettings, profile: BrowserProfile): ProfileSources {
  const has = (list: string[], v: string): boolean => list.includes(v)
  const restrictionsFromProfile = settings.restrictions.filter((r) =>
    has(profile.dietary_restrictions, r),
  )
  const restrictionsAdded = settings.restrictions.filter(
    (r) => !has(profile.dietary_restrictions, r),
  )
  const restrictionsDropped = profile.dietary_restrictions.filter(
    (r) => !has(settings.restrictions, r),
  )
  const dislikesDropped = profile.disliked_ingredients.filter((d) => !has(settings.dislikes, d))
  const servingsFromProfile =
    profile.household_size !== null && Number(settings.servings) === profile.household_size
  const servingsDiffer =
    profile.household_size !== null && Number(settings.servings) !== profile.household_size
  return {
    restrictionsFromProfile,
    restrictionsAdded,
    restrictionsDropped,
    dislikesDropped,
    servingsFromProfile,
    overridden:
      restrictionsAdded.length > 0 ||
      restrictionsDropped.length > 0 ||
      dislikesDropped.length > 0 ||
      servingsDiffer,
  }
}

const list = (text: string): string[] =>
  text
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean)

/** What is wrong with the form, in words, or null when it can be sent. */
export function settingsError(settings: PlanSettings): string | null {
  const days = Number(settings.days)
  if (!Number.isInteger(days) || days < 1 || days > MAX_DAYS)
    return `Days must be a whole number from 1 to ${MAX_DAYS}.`
  const servings = Number(settings.servings)
  if (!Number.isInteger(servings) || servings < 1 || servings > 24)
    return 'Servings must be a whole number from 1 to 24.'
  if (!isIsoDate(settings.startDate)) return 'Pick a start date.'
  if (settings.maxCookTime.trim() !== '') {
    const minutes = Number(settings.maxCookTime)
    if (!Number.isFinite(minutes) || minutes < 1)
      return 'Max cook time must be more than 0 minutes, or left blank.'
  }
  return null
}

/** The settings with one relaxation applied (what the server found would fill the missing days). */
export function applyRelaxation(
  settings: PlanSettings,
  relaxation: { kind: 'max_cook_time' | 'restriction' | 'avoid'; value: string | null },
): PlanSettings {
  if (relaxation.kind === 'max_cook_time') return { ...settings, maxCookTime: '' }
  if (relaxation.kind === 'restriction')
    return {
      ...settings,
      restrictions: settings.restrictions.filter((r) => r !== relaxation.value),
    }
  const wanted = (relaxation.value ?? '').toLowerCase()
  return {
    ...settings,
    avoidText: list(settings.avoidText)
      .filter((t) => t.toLowerCase() !== wanted)
      .join(', '),
  }
}

/**
 * The request body for this form. `daySpecs`/`exclude` are set when re-planning an existing plan. A plan keeps its
 * own start date (its identity: day i is always start + i), so re-planning passes it as `startDate`; the form's date
 * is for a NEW plan only. `servings` here is the default for days nobody has fixed: a day kept as it is carries its
 * own figure in its spec.
 */
export function toRequest(
  settings: PlanSettings,
  options: {
    daySpecs?: PlanDaySpec[]
    exclude?: string[]
    days?: number
    startDate?: string
  } = {},
): MealPlanRequest {
  return {
    days: options.days ?? Number(settings.days),
    servings: Number(settings.servings),
    start_date: options.startDate ?? settings.startDate,
    dietary_restrictions: settings.restrictions,
    avoid_ingredients: list(settings.avoidText),
    disliked_ingredients: settings.dislikes,
    max_cook_time_minutes: settings.maxCookTime.trim() ? Number(settings.maxCookTime) : undefined,
    ...(options.daySpecs ? { day_specs: options.daySpecs } : {}),
    ...(options.exclude && options.exclude.length > 0
      ? { exclude_recipe_ids: options.exclude }
      : {}),
  }
}
