import { act } from 'react'
import { createRoot } from 'react-dom/client'
import type { Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '@/api/client'
import { KeepRecommendation } from '@/components/kept/KeepRecommendation'
import type { KeptStatus } from '@/types/kept'
import type { RecommendationResult } from '@/types/recommendation'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const keepRecommendation = vi.fn()
vi.mock('@/api/kept', () => ({ keepRecommendation: (...a: unknown[]) => keepRecommendation(...a) }))
const getGroceryList = vi.fn()
vi.mock('@/api/grocery', () => ({ getGroceryList: (...a: unknown[]) => getGroceryList(...a) }))

const RESULT = {
  top_recommendation: { available: false },
  closest_recipe: { recipe_id: '9', name: 'Squash linguine' },
  grocery_list: {
    id: 1,
    status: 'active',
    created_at: '',
    sections: [
      {
        section: 'produce',
        items: ['butternut squash', 'sage'].map((name) => ({
          name,
          quantities: [],
          needed_for: [],
          importance: 'important',
          section: 'produce',
          is_staple: false,
          verify_note: null,
          checked: false,
        })),
      },
    ],
  },
} as unknown as RecommendationResult

let root: Root | undefined
let host: HTMLElement | undefined
const onKept = vi.fn()

async function mount(current: KeptStatus | null = null) {
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  await act(async () => {
    root?.render(
      <KeepRecommendation result={RESULT} sessionId="s2" current={current} onKept={onKept} />,
    )
  })
  return host
}
const button = (page: HTMLElement, label: string) =>
  [...page.querySelectorAll('button')].find((b) => b.textContent?.trim() === label)

beforeEach(() => {
  keepRecommendation.mockReset()
  keepRecommendation.mockResolvedValue({})
  getGroceryList.mockReset()
  getGroceryList.mockRejectedValue(
    new ApiError(404, { code: 'not_found', message: 'none', trace_id: null }),
  )
  onKept.mockReset()
})
afterEach(() => {
  if (root) act(() => root?.unmount())
  host?.remove()
  root = undefined
  host = undefined
})

describe('keeping a recommendation', () => {
  it('says what it will do, and keeps at once when nothing else has a claim', async () => {
    const page = await mount()
    expect(page.textContent).toContain('Puts its 2 missing items on your grocery list')
    await act(async () => button(page, 'Keep this recommendation')?.click())

    expect(keepRecommendation).toHaveBeenCalledTimes(1)
    expect(keepRecommendation.mock.calls[0]?.[0]).toMatchObject({
      session_id: 's2',
      recipe_id: '9',
      recipe_name: 'Squash linguine',
      replace: false,
    })
    expect(onKept).toHaveBeenCalled()
  })

  it('asks first when a confirmed plan owns the list, and says the plan is not changed', async () => {
    getGroceryList.mockResolvedValue({
      id: 1,
      status: 'active',
      created_at: '',
      sections: [],
      plan: {
        plan_id: 'p',
        start_date: '2026-12-14',
        end_date: '2026-12-18',
        day_count: 5,
        recipes: [],
      },
    })
    const page = await mount()
    await act(async () => button(page, 'Keep this recommendation')?.click())

    const ask = page.querySelector('[data-testid="keep-ask-plan"]')?.textContent ?? ''
    expect(ask).toContain(
      'Your confirmed meal plan (Mon Dec 14 to Fri Dec 18) owns your grocery list',
    )
    expect(ask).toContain('adds its 2 items to that list')
    expect(ask).toContain('The plan itself is not changed.')
    expect(keepRecommendation).not.toHaveBeenCalled()

    await act(async () => button(page, 'Keep it')?.click())
    expect(keepRecommendation.mock.calls[0]?.[0]).toMatchObject({ replace: false })
  })

  it('asks before replacing another kept recommendation, naming it and its progress', async () => {
    const page = await mount({
      kept: {
        session_id: 's1',
        recipe_id: 'r1',
        recipe_name: 'Pierogi',
        servings: 2,
        item_names: [],
        kept_at: null,
      },
      have: 2,
      total: 4,
    })
    await act(async () => button(page, 'Keep this recommendation')?.click())

    expect(page.querySelector('[data-testid="keep-ask-replace"]')?.textContent).toContain(
      'You are already working toward Pierogi (2 of 4 ingredients in your pantry). Keeping this replaces it',
    )
    expect(keepRecommendation).not.toHaveBeenCalled()

    await act(async () => button(page, 'Replace it and keep this')?.click())
    expect(keepRecommendation.mock.calls[0]?.[0]).toMatchObject({ replace: true })
  })

  it('"Not now" changes nothing', async () => {
    getGroceryList.mockResolvedValue({
      id: 1,
      status: 'active',
      created_at: '',
      sections: [],
      plan: {
        plan_id: 'p',
        start_date: '2026-12-14',
        end_date: '2026-12-18',
        day_count: 5,
        recipes: [],
      },
    })
    const page = await mount()
    await act(async () => button(page, 'Keep this recommendation')?.click())
    await act(async () => button(page, 'Not now')?.click())
    expect(keepRecommendation).not.toHaveBeenCalled()
    expect(page.querySelector('[data-testid="keep-offer"]')).not.toBeNull()
  })

  it('shows the server’s refusal', async () => {
    keepRecommendation.mockRejectedValue(
      new ApiError(409, {
        code: 'conflict',
        message: 'You are already working toward Pierogi.',
        trace_id: null,
      }),
    )
    const page = await mount()
    await act(async () => button(page, 'Keep this recommendation')?.click())
    expect(page.querySelector('[role="alert"]')?.textContent).toBe(
      'You are already working toward Pierogi.',
    )
  })
})
