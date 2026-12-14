import { describe, expect, it } from 'vitest'

import { EMPTY_PROFILE, type BrowserProfile } from '@/lib/browserProfile'
import {
  profileSources,
  resetToProfile,
  settingsError,
  settingsFromProfile,
  toRequest,
} from '@/lib/planSettings'

const profile: BrowserProfile = {
  ...EMPTY_PROFILE,
  dietary_restrictions: ['vegetarian', 'nut-free'],
  disliked_ingredients: ['mushroom'],
  household_size: 3,
}

describe('settingsFromProfile', () => {
  it('opens with the profile’s restrictions, dislikes and household size, and today as the start', () => {
    const s = settingsFromProfile(profile, '2026-12-13')
    expect(s.restrictions).toEqual(['vegetarian', 'nut-free'])
    expect(s.dislikes).toEqual(['mushroom'])
    expect(s.servings).toBe('3')
    expect(s.startDate).toBe('2026-12-13')
  })

  it('falls back to the usual defaults for a profile with nothing in it', () => {
    const s = settingsFromProfile(EMPTY_PROFILE, '2026-12-13')
    expect(s).toMatchObject({ servings: '2', days: '5', restrictions: [], dislikes: [] })
  })

  it('copies the lists, so editing the form can never edit the profile', () => {
    const s = settingsFromProfile(profile, '2026-12-13')
    s.restrictions.push('vegan')
    expect(profile.dietary_restrictions).toEqual(['vegetarian', 'nut-free'])
  })
})

describe('profileSources', () => {
  it('says which values came from the profile and that nothing was overridden', () => {
    const s = settingsFromProfile(profile, '2026-12-13')
    expect(profileSources(s, profile)).toMatchObject({
      restrictionsFromProfile: ['vegetarian', 'nut-free'],
      restrictionsAdded: [],
      restrictionsDropped: [],
      servingsFromProfile: true,
      overridden: false,
    })
  })

  it('reports a per-plan override: guests this week, one restriction switched off', () => {
    const s = {
      ...settingsFromProfile(profile, '2026-12-13'),
      servings: '6',
      restrictions: ['nut-free', 'vegan'],
    }
    expect(profileSources(s, profile)).toMatchObject({
      restrictionsFromProfile: ['nut-free'],
      restrictionsAdded: ['vegan'],
      restrictionsDropped: ['vegetarian'],
      servingsFromProfile: false,
      overridden: true,
    })
  })

  it('does not call a profile with no household size "overridden" for having servings', () => {
    const s = settingsFromProfile(EMPTY_PROFILE, '2026-12-13')
    expect(profileSources(s, EMPTY_PROFILE).overridden).toBe(false)
  })
})

describe('resetToProfile', () => {
  it('restores the profile values and keeps dates and typed fields', () => {
    const edited = {
      ...settingsFromProfile(profile, '2026-12-13'),
      servings: '9',
      restrictions: [],
      avoidText: 'cilantro',
      startDate: '2026-12-20',
    }
    expect(resetToProfile(edited, profile)).toMatchObject({
      servings: '3',
      restrictions: ['vegetarian', 'nut-free'],
      avoidText: 'cilantro',
      startDate: '2026-12-20',
    })
  })
})

describe('toRequest', () => {
  it('sends restrictions and soft dislikes as what they are, with the start date', () => {
    const s = { ...settingsFromProfile(profile, '2026-12-13'), avoidText: 'peanuts, shellfish ' }
    expect(toRequest(s)).toMatchObject({
      days: 5,
      servings: 3,
      start_date: '2026-12-13',
      dietary_restrictions: ['vegetarian', 'nut-free'],
      disliked_ingredients: ['mushroom'],
      avoid_ingredients: ['peanuts', 'shellfish'],
    })
  })

  it('carries day specs and exclusions only when re-planning', () => {
    const s = settingsFromProfile(profile, '2026-12-13')
    expect(toRequest(s)).not.toHaveProperty('day_specs')
    const again = toRequest(s, { daySpecs: [{ state: 'open' }], exclude: ['r1'], days: 1 })
    expect(again).toMatchObject({
      days: 1,
      day_specs: [{ state: 'open' }],
      exclude_recipe_ids: ['r1'],
    })
  })
})

describe('settingsError', () => {
  const ok = settingsFromProfile(profile, '2026-12-13')
  it('accepts a normal form', () => expect(settingsError(ok)).toBeNull())
  it.each([
    [{ days: '0' }, /Days/],
    [{ days: '15' }, /Days/],
    [{ servings: '1.5' }, /Servings/],
    [{ startDate: '' }, /start date/],
    [{ maxCookTime: '-5' }, /cook time/],
  ])('refuses %j in words', (patch, message) => {
    expect(settingsError({ ...ok, ...patch })).toMatch(message)
  })
})
