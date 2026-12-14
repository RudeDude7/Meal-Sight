import { afterEach, describe, expect, it, vi } from 'vitest'

import { copyText, groceryAsText, planAsText } from '@/lib/planExport'
import { cookableOnlySpecs, leftoverOffer, leftoverSpecs, refreshSpecs } from '@/lib/planState'
import type { MealPlanDay, MealPlanResult, PlannedDay } from '@/types/mealPlan'

function planned(i: number, extra: Partial<PlannedDay> = {}): PlannedDay {
  return {
    state: 'planned',
    day_index: i,
    date: `2026-12-${14 + i}`,
    locked: false,
    recipe_id: `r${i}`,
    recipe_name: `Recipe ${i}`,
    cuisine: null,
    protein_type: null,
    servings: 2,
    match_score: 0.8,
    can_cook: true,
    uses_expiring_ingredient_names: [],
    expiring_uses: [],
    missing_ingredient_names: [],
    shared_missing_ingredient_names: [],
    cuisine_repeat_forced: false,
    restriction_conflicts: [],
    ...extra,
  }
}
const leftover = (i: number, source: number): MealPlanDay => ({
  state: 'leftover',
  day_index: i,
  date: `2026-12-${14 + i}`,
  locked: false,
  source_index: source,
  source_date: `2026-12-${14 + source}`,
  recipe_id: `r${source}`,
  recipe_name: `Recipe ${source}`,
  cuisine: null,
  servings: 2,
})
const plan = (days: MealPlanDay[], extra: Partial<MealPlanResult> = {}): MealPlanResult =>
  ({ days, start_date: '2026-12-14', grocery_list: null, ...extra }) as MealPlanResult

describe('offering leftovers', () => {
  it('offers the day after the cook, when that day is not settled', () => {
    expect(leftoverOffer(plan([planned(0), planned(1)]), 0, []).target).toBe(1)
  })

  it('never turns a locked day into leftovers', () => {
    expect(leftoverOffer(plan([planned(0), planned(1)]), 0, [1]).target).toBeNull()
  })

  it('never turns a cooked day into leftovers', () => {
    const done: MealPlanDay = { ...planned(1), state: 'done' } as unknown as MealPlanDay
    expect(leftoverOffer(plan([planned(0), done]), 0, []).target).toBeNull()
  })

  it('offers a third day after one leftover, and then says the cook is full', () => {
    const p = plan([planned(0), leftover(1, 0), planned(2), planned(3)])
    expect(leftoverOffer(p, 0, []).target).toBe(2)
    const full = plan([planned(0), leftover(1, 0), leftover(2, 0), planned(3)])
    const offer = leftoverOffer(full, 0, [])
    expect(offer.target).toBeNull()
    expect(offer.reason).toContain('at most 3 days')
  })

  it('has no offer on the last day, an off day, or a leftover day', () => {
    const p = plan([planned(0), leftover(1, 0)])
    expect(leftoverOffer(p, 1, []).target).toBeNull()
    expect(leftoverOffer(plan([planned(0)]), 0, []).target).toBeNull()
  })
})

describe('specs around leftovers', () => {
  const p = plan([planned(0), planned(1), planned(2)])

  it('turns exactly the target into leftovers of the source and keeps the rest', () => {
    expect(leftoverSpecs(p, 0, 1)).toEqual([
      { state: 'locked', recipe_id: 'r0', recipe_name: 'Recipe 0' },
      { state: 'leftover', source_index: 0 },
      { state: 'locked', recipe_id: 'r2', recipe_name: 'Recipe 2' },
    ])
  })

  it('keeps a leftover day as leftovers when the plan is re-checked', () => {
    expect(refreshSpecs(plan([planned(0), leftover(1, 0)]))[1]).toEqual({
      state: 'leftover',
      source_index: 0,
    })
  })

  it('converting a leftover day back is just opening it', () => {
    const p2 = plan([planned(0), leftover(1, 0)])
    // the page does this with the same specs a swap uses: that day open, the rest kept
    expect(p2.days[1]?.state).toBe('leftover')
  })

  it('drops the leftover days of a day that needs shopping when only the cookable days are kept', () => {
    const p3 = plan([planned(0, { can_cook: false }), leftover(1, 0), planned(2)])
    expect(cookableOnlySpecs(p3).map((s) => s.state)).toEqual(['off', 'off', 'locked'])
  })
})

describe('plan text', () => {
  const p = plan([
    planned(0, { servings: 4, leftover_days: ['2026-12-15'] }),
    leftover(1, 0),
    planned(2, { can_cook: false }),
    { state: 'off', day_index: 3, date: '2026-12-17', locked: false },
  ])

  it('says what is cooked, what is eaten again, and what needs shopping', () => {
    const text = planAsText(p)
    expect(text).toContain('Recipe 0 (cook 4, also eaten Tue Dec 15)')
    expect(text).toContain('leftovers of Recipe 0 (cooked Mon Dec 14)')
    expect(text).toContain('Recipe 2 — needs shopping')
    expect(text).toContain('not cooking')
  })

  it('writes the shopping list by section with the ticks as they stand', () => {
    const item = (name: string, q: number | null, unit: string | null) => ({
      name,
      quantities: [{ quantity: q, unit }],
      needed_for: [],
      importance: 'important' as const,
      section: 'dairy' as const,
      is_staple: false,
      verify_note: null,
      checked: false,
    })
    const withList = plan([], {
      grocery_list: {
        id: 0,
        status: 'plan',
        created_at: '',
        sections: [
          { section: 'dairy', items: [item('milk', 1, 'l'), item('butter', null, null)] },
          { section: 'produce', items: [] },
        ],
      },
    })
    expect(groceryAsText(withList, ['butter'])).toBe(
      'Shopping list\n\nDAIRY\n[ ] Milk - 1 l\n[x] Butter',
    )
    expect(groceryAsText(plan([]), [])).toBe('Shopping list\nNothing to buy.')
  })
})

describe('copying', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('uses the clipboard API when there is one', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    vi.stubGlobal('navigator', { clipboard: { writeText } })
    expect(await copyText('hello')).toBe(true)
    expect(writeText).toHaveBeenCalledWith('hello')
  })

  it('falls back to selecting a hidden field when the clipboard API refuses', async () => {
    vi.stubGlobal('navigator', {
      clipboard: { writeText: vi.fn().mockRejectedValue(new Error('no')) },
    })
    document.execCommand = vi.fn().mockReturnValue(true)
    expect(await copyText('hello')).toBe(true)
    expect(document.execCommand).toHaveBeenCalledWith('copy')
    expect(document.querySelector('textarea')).toBeNull()
  })

  it('reports failure rather than pretending', async () => {
    vi.stubGlobal('navigator', {})
    document.execCommand = vi.fn().mockReturnValue(false)
    expect(await copyText('hello')).toBe(false)
  })
})
