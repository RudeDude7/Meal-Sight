import { describe, expect, it } from 'vitest'

import { describePantryUpdate } from '@/lib/pantryNotice'

const update = (added: number, updated: number) => ({
  identified_count: added + updated,
  added_count: added,
  updated_count: updated,
  added_names: [],
  updated_names: [],
})

describe('describePantryUpdate', () => {
  it('says how many items the photo added', () => {
    expect(describePantryUpdate(update(18, 0))).toBe(
      'Added 18 items from your photo to your pantry.',
    )
    expect(describePantryUpdate(update(1, 0))).toBe('Added 1 item from your photo to your pantry.')
  })

  it('says added and updated separately when both happened', () => {
    expect(describePantryUpdate(update(12, 3))).toBe(
      'Added 12 items from your photo to your pantry and updated 3 items you already had.',
    )
  })

  it('does not call quantity updates additions', () => {
    expect(describePantryUpdate(update(0, 2))).toBe('Updated 2 items you already had.')
  })

  it('claims nothing when nothing was written', () => {
    expect(describePantryUpdate(null)).toBeNull()
    expect(describePantryUpdate(undefined)).toBeNull()
    expect(describePantryUpdate(update(0, 0))).toBeNull()
  })

  it('says when a count was rounded because the item is used whole', () => {
    const rounded = { ...update(1, 0), rounded: [{ name: 'packet', from: 1.5, to: 2 }] }
    expect(describePantryUpdate(rounded)).toBe(
      'Added 1 item from your photo to your pantry. The photo showed 1.5 packet; it is used whole, so 2 was recorded.',
    )
  })
})
