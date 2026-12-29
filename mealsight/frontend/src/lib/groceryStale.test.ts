import { describe, expect, it } from 'vitest'

import { serverListDiffers } from '@/lib/groceryStale'
import type { MealPlanResult } from '@/types/mealPlan'
import type { GroceryList, GroceryListItem } from '@/types/pantry'

function item(name: string, extra: Partial<GroceryListItem> = {}): GroceryListItem {
  return {
    name,
    quantities: [],
    needed_for: [],
    importance: 'important',
    section: 'dairy',
    is_staple: false,
    verify_note: null,
    checked: false,
    ...extra,
  }
}

function fresh(...names: string[]): MealPlanResult {
  return {
    grocery_list: { sections: [{ section: 'dairy', items: names.map((n) => item(n)) }] },
  } as unknown as MealPlanResult
}

function server(
  items: GroceryListItem[],
  plan: { dismissed?: string[]; stocked?: string[] } = {},
  released: string[] = [],
): GroceryList {
  return {
    id: 1,
    status: 'active',
    created_at: '2026-12-29T00:00:00',
    sections: [{ section: 'dairy', items }],
    plan: { plan_id: 'p', start_date: '', end_date: '', day_count: 1, recipes: [], ...plan },
    stocked_released: released,
  }
}

describe('serverListDiffers', () => {
  it('is silent when the server list is the plan’s list', () => {
    expect(
      serverListDiffers(server([item('onion'), item('sour cream')]), fresh('onion', 'sour cream')),
    ).toBe(false)
  })

  it('is stale when a line the plan needs is missing from the server list', () => {
    expect(serverListDiffers(server([item('onion')]), fresh('onion', 'sour cream'))).toBe(true)
  })

  it('is silent for a line the user took off, or bought and the pantry still holds', () => {
    expect(
      serverListDiffers(
        server([item('onion')], { dismissed: ['sour cream'] }),
        fresh('onion', 'sour cream'),
      ),
    ).toBe(false)
    expect(
      serverListDiffers(
        server([item('onion')], { stocked: ['sour cream'] }),
        fresh('onion', 'sour cream'),
      ),
    ).toBe(false)
  })

  it('is stale for a stocked line whose pantry row is gone (the case the browser’s stored plan cannot see)', () => {
    const list = server([item('onion')], { stocked: ['sour cream'] }, ['sour cream'])
    expect(serverListDiffers(list, fresh('onion', 'sour cream'))).toBe(true)
  })

  it('is stale for a plain line the plan no longer needs, but not for the user’s own, kept or ticked ones', () => {
    expect(serverListDiffers(server([item('onion'), item('leek')]), fresh('onion'))).toBe(true)
    const own = [
      item('onion'),
      item('leek', { manual: true }),
      item('kale', { for_kept: true }),
      item('rice', { checked: true }),
    ]
    expect(serverListDiffers(server(own), fresh('onion'))).toBe(false)
  })

  it('is silent for a list that is not a plan’s', () => {
    expect(
      serverListDiffers({ ...server([item('onion')]), plan: null }, fresh('onion', 'sour cream')),
    ).toBe(false)
  })
})
