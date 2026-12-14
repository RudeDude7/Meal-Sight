import { describe, expect, it } from 'vitest'

import { groceryLineText } from '@/lib/groceryText'
import type { GroceryListItem } from '@/types/pantry'

const base: GroceryListItem = {
  name: 'potato',
  quantities: [
    { quantity: 1, unit: 'Cup' },
    { quantity: 200, unit: 'G' },
  ],
  needed_for: [],
  importance: 'important',
  section: 'produce',
  is_staple: false,
  verify_note: null,
  checked: false,
}

describe('groceryLineText', () => {
  it('uses the server wording when there is some, capitalising only the first letter', () => {
    expect(groceryLineText({ ...base, quantity_text: '2 potatoes' })).toBe('2 potatoes')
    expect(groceryLineText({ ...base, quantity_text: 'potato - 1 cup plus 200 g' })).toBe(
      'Potato - 1 cup plus 200 g',
    )
  })

  it('for an older saved list joins the totals plainly, in lower case', () => {
    expect(groceryLineText(base)).toBe('Potato - 1 cup plus 200 g')
  })

  it('is the name alone when no amount was stated', () => {
    expect(groceryLineText({ ...base, quantities: [{ quantity: null, unit: null }] })).toBe(
      'Potato',
    )
  })
})
