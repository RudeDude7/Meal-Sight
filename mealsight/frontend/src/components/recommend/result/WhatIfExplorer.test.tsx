import { act } from 'react'
import { createRoot } from 'react-dom/client'
import type { Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { WhatIfExplorer } from '@/components/recommend/result/WhatIfExplorer'
import type { ExploreContext, ExploreResult } from '@/types/recommendation'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const exploreWhatIf = vi.fn()
const addPantryItem = vi.fn()
vi.mock('@/api/recommend', () => ({ exploreWhatIf: (...a: unknown[]) => exploreWhatIf(...a) }))
vi.mock('@/api/pantry', () => ({ addPantryItem: (...a: unknown[]) => addPantryItem(...a) }))
vi.mock('@/api/recipes', () => ({ getRecipe: vi.fn() }))

const CONTEXT: ExploreContext = {
  recipe_ids: ['cookies'],
  pantry_names: ['flour'],
  dietary_restrictions: ['vegetarian'],
  avoid_terms: [],
  avoid_dishes: [],
  disliked_terms: [],
}

const base: ExploreResult = {
  pool_size: 19,
  considered: 18,
  excluded: [{ name: 'Chicken Soup', reason: 'not vegetarian' }],
  ticked: [],
  dropped_ticks: [],
  unenforced_restrictions: [],
  ingredients: [
    { name: 'egg', importance: 'critical', needed_by: 2, unlocks_alone: 0, unlocks: [] },
    { name: 'sugar', importance: 'critical', needed_by: 1, unlocks_alone: 0, unlocks: [] },
  ],
  cookable: [],
  cookable_before: 0,
  closest: [],
  elapsed_ms: 2,
}

const cookies = {
  recipe_id: 'cookies',
  name: 'Peanut Butter Cookies',
  cuisine: null,
  cook_time_minutes: 20,
  match_score: 1,
  can_cook: true,
  still_missing: [],
  newly_cookable: true,
}

let root: Root | undefined
let container: HTMLElement | undefined
beforeEach(() => {
  vi.useFakeTimers()
  exploreWhatIf.mockReset()
  addPantryItem.mockReset()
  exploreWhatIf.mockImplementation(async (_ctx: ExploreContext, ticked: string[]) => {
    if (ticked.includes('egg') && ticked.includes('sugar')) {
      return { ...base, ticked, ingredients: [], cookable: [cookies] }
    }
    if (ticked.includes('chicken')) {
      return {
        ...base,
        ticked: ticked.filter((t) => t !== 'chicken'),
        dropped_ticks: [{ name: 'chicken', reason: 'it is not vegetarian' }],
      }
    }
    return { ...base, ticked }
  })
})
afterEach(() => {
  if (root) act(() => root?.unmount())
  container?.remove()
  root = undefined
  container = undefined
  vi.useRealTimers()
})

async function settle(): Promise<void> {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(300)
  })
}

async function mount(snapshotNote: string | null = null): Promise<HTMLElement> {
  container = document.createElement('div')
  document.body.appendChild(container)
  root = createRoot(container)
  act(() => root?.render(<WhatIfExplorer explore={CONTEXT} snapshotNote={snapshotNote} />))
  await settle()
  return container
}

async function tick(el: HTMLElement, name: string): Promise<void> {
  const box = el.querySelector(`[aria-label="Have ${name}"]`) as HTMLInputElement
  await act(async () => box.click())
  await settle()
}

describe('WhatIfExplorer', () => {
  it('shows the shared sufficiency note on a card that carries one, and nothing on one that does not', async () => {
    const withNote = {
      ...cookies,
      sufficiency: {
        servings: 4,
        checked_count: 1,
        not_checked_count: 2,
        short: [
          {
            name: 'Eggs',
            importance: 'critical',
            status: 'short' as const,
            need: 3,
            have: 1,
            unit: null,
            note: 'Eggs: have 1 of 3',
          },
        ],
        not_checked: [
          {
            name: 'Flour',
            importance: 'important',
            status: 'not_checked' as const,
            need: null,
            have: null,
            unit: null,
            note: 'the pantry holds it as 1 bag with no amount entered',
          },
          {
            name: 'Sugar',
            importance: 'important',
            status: 'not_checked' as const,
            need: null,
            have: null,
            unit: null,
            note: 'the recipe gives no amount',
          },
        ],
      },
    }
    exploreWhatIf.mockImplementation(async (_ctx: ExploreContext, ticked: string[]) =>
      ticked.length >= 2
        ? { ...base, ticked, ingredients: [], cookable: [withNote] }
        : { ...base, ticked },
    )
    const el = await mount()
    expect(el.querySelector('[data-testid="sufficiency"]')).toBeNull()

    await tick(el, 'egg')
    await tick(el, 'sugar')

    expect(el.querySelector('[data-testid="sufficiency-short"]')?.textContent).toContain(
      'Eggs: have 1 of 3',
    )
    expect(el.querySelector('[data-testid="sufficiency-not-checked"]')?.textContent).toContain(
      'Quantities not checked for 2 of 3 lines you have.',
    )
  })

  it('always says the search is a filtered shortlist, not the whole corpus, and what was left out', async () => {
    const el = await mount()
    const scope = el.querySelector('[data-testid="explore-scope"]')?.textContent ?? ''
    expect(scope).toMatch(/Searches the 19 recipes shortlisted/)
    expect(scope).toMatch(/not every recipe/)
    expect(scope).toMatch(/1 of the shortlist was left out: Chicken Soup not vegetarian\./)
  })

  it('counts the shortlist, not what is left of it, and says why when nothing is left (a disliked ingredient)', async () => {
    exploreWhatIf.mockResolvedValue({
      ...base,
      pool_size: 1,
      considered: 0,
      excluded: [{ name: 'Chickpea Fajitas', reason: 'contains cilantro, which you dislike' }],
      ingredients: [],
    })
    const el = await mount()
    const scope = el.querySelector('[data-testid="explore-scope"]')?.textContent ?? ''
    expect(scope).toMatch(/Searches the 1 recipe shortlisted/)
    expect(scope).not.toMatch(/Searches the 0/)
    expect(scope).toMatch(/Chickpea Fajitas contains cilantro, which you dislike/)
    expect(scope).not.toMatch(/breaks your diet or avoid list/)
    expect(el.textContent).toMatch(/Every recipe on the shortlist was left out/)
    expect(el.textContent).not.toMatch(/Nothing missing across the shortlist/)
  })

  it('says a disliked recipe was kept when everything left on the shortlist contains it', async () => {
    exploreWhatIf.mockResolvedValue({
      ...base,
      pool_size: 1,
      considered: 1,
      excluded: [],
      kept_despite_dislike: [
        { name: 'Chickpea Fajitas', reason: 'contains cilantro, which you dislike' },
      ],
    })
    const el = await mount()
    expect(el.querySelector('[data-testid="explore-scope"]')?.textContent).toMatch(
      /Kept although Chickpea Fajitas contains something you dislike: nothing else on the shortlist is free of it/,
    )
  })

  it('shows the transition: one tick opens nothing, two open the recipe', async () => {
    const el = await mount()
    await tick(el, 'egg')
    expect(el.querySelector('[data-testid="explore-answer"]')?.textContent).toMatch(
      /With egg, still nothing is cookable/,
    )
    await tick(el, 'sugar')
    const answer = el.querySelector('[data-testid="explore-answer"]')?.textContent ?? ''
    expect(answer).toMatch(/With egg and sugar, 1 recipe becomes cookable/)
    expect(answer).toMatch(/Now cookable: Peanut Butter Cookies/)
    expect(el.textContent).toMatch(/now cookable/)
    expect(el.textContent).toMatch(/match 1\.00/)
  })

  it('writes nothing to the pantry on ticking, only when the button is pressed', async () => {
    addPantryItem.mockResolvedValue({})
    const el = await mount()
    await tick(el, 'egg')
    await tick(el, 'sugar')
    expect(addPantryItem).not.toHaveBeenCalled()
    const button = [...el.querySelectorAll('button')].find(
      (b) => b.textContent === 'Add these to my pantry',
    ) as HTMLButtonElement
    await act(async () => button.click())
    await settle()
    expect(addPantryItem).toHaveBeenCalledTimes(2)
    expect(addPantryItem.mock.calls[0]?.[0]).toMatchObject({
      name: 'egg',
      category: 'auto',
      mode: 'add',
    })
  })

  it('shows why a ticked ingredient was left out instead of ignoring it', async () => {
    exploreWhatIf.mockResolvedValue({
      ...base,
      dropped_ticks: [{ name: 'chicken', reason: 'it is not vegetarian' }],
    })
    const el = await mount()
    const dropped = el.querySelector('[data-testid="explore-dropped"]')?.textContent ?? ''
    expect(dropped).toBe('Left out chicken: it is not vegetarian.')
  })

  it('says an ingredient that unlocks nothing alone is still needed by several recipes', async () => {
    const el = await mount()
    expect(el.textContent).toMatch(/unlocks none on its own · needed by 2 recipes/)
  })
})

describe('WhatIfExplorer on a recommendation brought back from an earlier visit', () => {
  it('says that its pantry is the one saved with the recommendation, above the what-if', async () => {
    const el = await mount(
      'The what-if below uses the pantry as it was when this was made, not now.',
    )

    expect(el.querySelector('[data-testid="explore-snapshot"]')?.textContent).toContain(
      'pantry as it was when this was made',
    )
  })

  it('says nothing of the kind on a live result', async () => {
    const el = await mount()

    expect(el.querySelector('[data-testid="explore-snapshot"]')).toBeNull()
  })

  it('still re-matches against the saved snapshot: the warning does not make it recompute live', async () => {
    const el = await mount('snapshot')

    await tick(el, 'egg')

    expect(exploreWhatIf).toHaveBeenLastCalledWith(CONTEXT, ['egg'], expect.anything())
  })
})
