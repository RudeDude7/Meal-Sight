import { beforeEach, describe, expect, it } from 'vitest'

import {
  CUISINE_OPTIONS,
  EMPTY_PROFILE,
  ONBOARDING_STORAGE_KEY,
  PROFILE_STORAGE_KEY,
  RESTRICTION_OPTIONS,
  clearStoredProfile,
  loadOnboardingStatus,
  loadProfile,
  profileToRequestField,
  saveOnboardingStatus,
  saveProfile,
  sanitizeProfile,
} from '@/lib/browserProfile'

beforeEach(() => localStorage.clear())

describe('what the browser profile contains', () => {
  it('has no field that nothing reads', () => {
    expect(Object.keys(EMPTY_PROFILE).sort()).toEqual([
      'dietary_restrictions',
      'disliked_ingredients',
      'favourite_cuisines',
      'household_size',
      'preferred_cook_time_minutes',
      'protein_preference',
    ])
    const sanitized = sanitizeProfile({ cooking_skill: 'advanced', budget_sensitivity: 'budget' })
    expect(sanitized).not.toHaveProperty('cooking_skill')
    expect(sanitized).not.toHaveProperty('budget_sensitivity')
  })

  it('does not offer restrictions the backend cannot enforce', () => {
    const offered = RESTRICTION_OPTIONS.map((o) => o.value) as string[]
    for (const unenforced of ['low-carb', 'keto', 'low-sodium', 'low-fat', 'paleo']) {
      expect(offered).not.toContain(unenforced)
    }
    expect(CUISINE_OPTIONS).toContain('Indian')
  })

  it('drops unknown restrictions, wrong types and out-of-range numbers instead of sending them', () => {
    const clean = sanitizeProfile({
      dietary_restrictions: ['vegetarian', 'fruitarian', 7],
      household_size: 99,
      preferred_cook_time_minutes: 'soon',
      favourite_cuisines: ['Italian', 'Atlantean'],
    })
    expect(clean.dietary_restrictions).toEqual(['vegetarian'])
    expect(clean.household_size).toBeNull()
    expect(clean.preferred_cook_time_minutes).toBeNull()
    expect(clean.favourite_cuisines).toEqual(['Italian'])
  })
})

describe('storage and the request field', () => {
  it('a stored restriction survives a reload and is sent with the request', () => {
    saveProfile({ ...EMPTY_PROFILE, dietary_restrictions: ['vegetarian'] })
    const reloaded = loadProfile()
    expect(reloaded.dietary_restrictions).toEqual(['vegetarian'])
    expect(JSON.parse(profileToRequestField(reloaded) ?? 'null')).toEqual({
      dietary_restrictions: ['vegetarian'],
    })
  })

  it('skipping onboarding sends nothing, so the server behaves as before', () => {
    expect(profileToRequestField(loadProfile())).toBeNull()
    saveProfile(EMPTY_PROFILE)
    expect(localStorage.getItem(PROFILE_STORAGE_KEY)).toBeNull()
  })

  it('a corrupted stored value reads as an empty profile instead of breaking requests', () => {
    localStorage.setItem(PROFILE_STORAGE_KEY, '{not json')
    expect(profileToRequestField(loadProfile())).toBeNull()
    localStorage.setItem(PROFILE_STORAGE_KEY, JSON.stringify({ dietary_restrictions: ['made-up'] }))
    expect(profileToRequestField(loadProfile())).toBeNull()
  })

  it('clearing removes the profile and the onboarding mark', () => {
    saveProfile({ ...EMPTY_PROFILE, dietary_restrictions: ['vegan'] })
    saveOnboardingStatus('done')
    clearStoredProfile()
    expect(localStorage.getItem(PROFILE_STORAGE_KEY)).toBeNull()
    expect(localStorage.getItem(ONBOARDING_STORAGE_KEY)).toBeNull()
    expect(profileToRequestField(loadProfile())).toBeNull()
    expect(loadOnboardingStatus()).toBe('unseen')
  })
})
