import { beforeEach, describe, expect, it } from 'vitest'

import {
  RECIPE_COOK_KEEP_HOURS,
  RECIPE_COOK_KEY,
  cookEntryFor,
  rememberReceipt,
  startAnotherCook,
} from '@/lib/recipeCook'
import type { CookResponse } from '@/types/cook'

const RECEIPT = { meal: { id: 12 }, deducted: [], skipped: [] } as unknown as CookResponse
const NOW = Date.parse('2026-12-27T12:00:00Z')
const HOUR = 3_600_000

beforeEach(() => localStorage.clear())

describe('the cook the recipe page keeps', () => {
  it('gives the same key on every visit until it is cooked again, so a reload is a replay', () => {
    const first = cookEntryFor('53019', NOW)
    expect(cookEntryFor('53019', NOW + HOUR).key).toBe(first.key)
    expect(first.key).toMatch(/^recipe-page:53019:/)
  })

  it('keeps one cook per recipe', () => {
    expect(cookEntryFor('1', NOW).key).not.toBe(cookEntryFor('2', NOW).key)
  })

  it('keeps the receipt with the cook, and a reload finds it', () => {
    const entry = cookEntryFor('53019', NOW)
    rememberReceipt('53019', entry, RECEIPT, NOW)
    const reloaded = cookEntryFor('53019', NOW + HOUR)
    expect(reloaded.receipt).toEqual(RECEIPT)
    expect(reloaded.key).toBe(entry.key)
    expect(cookEntryFor('53020', NOW + HOUR).receipt).toBeUndefined() // another recipe is not cooked
  })

  it('starts another cook on purpose with a new key and no receipt, and keeps that one', () => {
    const entry = cookEntryFor('53019', NOW)
    rememberReceipt('53019', entry, RECEIPT, NOW)
    const again = startAnotherCook('53019', NOW + HOUR)
    expect(again.key).not.toBe(entry.key)
    expect(again.receipt).toBeUndefined()
    expect(cookEntryFor('53019', NOW + 2 * HOUR).key).toBe(again.key)
  })

  it('lets a cook go after a day, so cooking the same dish tomorrow is not blocked', () => {
    const entry = cookEntryFor('53019', NOW)
    rememberReceipt('53019', entry, RECEIPT, NOW)
    const later = cookEntryFor('53019', NOW + (RECIPE_COOK_KEEP_HOURS + 1) * HOUR)
    expect(later.key).not.toBe(entry.key)
    expect(later.receipt).toBeUndefined()
  })

  it('ignores storage it cannot read', () => {
    localStorage.setItem(RECIPE_COOK_KEY, '{not json')
    expect(cookEntryFor('53019', NOW).key).toMatch(/^recipe-page:53019:/)
    localStorage.setItem(RECIPE_COOK_KEY, JSON.stringify({ version: 9, entries: 'x' }))
    expect(cookEntryFor('53019', NOW).key).toMatch(/^recipe-page:53019:/)
  })
})
