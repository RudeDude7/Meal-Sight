import { act } from 'react'
import { createRoot } from 'react-dom/client'
import type { Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { CookResponse } from '@/types/cook'
import type { PantryItem } from '@/types/pantry'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const postCook = vi.fn()
const getPantry = vi.fn()
vi.mock('@/api/cook', () => ({ postCook: (...a: unknown[]) => postCook(...a) as unknown }))
vi.mock('@/api/pantry', () => ({ getPantry: (...a: unknown[]) => getPantry(...a) as unknown }))

const { CookThis } = await import('@/components/recommend/result/CookThis')

const RECEIPT_TEXT = 'Butter: 500 g → 475 g'
const cooked = (replay: boolean, rating: number | null = null): CookResponse =>
  ({
    meal: {
      id: 7,
      recipe_id: 'r1',
      recipe_name: 'Hotpot',
      cuisine: null,
      meal_type: null,
      date: '2026-12-29',
      rating,
      servings_made: 2,
      ingredients_used: null,
      notes: null,
      cooked_at: '2026-12-29T12:00:00',
    },
    deducted: [
      {
        name: 'Butter',
        before: 500,
        after: 475,
        quantity_removed: 25,
        quantity_requested: 25,
        short_by: 0,
        unit: 'g',
        before_text: '500 g',
        after_text: '475 g',
      },
    ],
    skipped: [],
    preferences_before: null,
    preferences_after: null,
    pantry_deduction_error: null,
    idempotent_replay: replay,
  }) as CookResponse
const butter = (remaining: number): PantryItem =>
  ({
    id: 1,
    name: 'butter',
    display_name: 'Butter',
    quantity: 1,
    unit: 'container',
    category: 'dairy',
    package_amount: 500,
    package_unit: 'g',
    remaining_amount: remaining,
    fullness: remaining / 500,
  }) as PantryItem

let root: Root | undefined
let host: HTMLElement | undefined
beforeEach(() => {
  postCook.mockReset()
  getPantry.mockReset()
})
afterEach(() => {
  if (root) act(() => root?.unmount())
  host?.remove()
  root = undefined
})

async function cookOnce(): Promise<HTMLElement> {
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  await act(async () =>
    root?.render(<CookThis recipeId="r1" defaultServings={2} cuisine={null} idempotencyKey="k" />),
  )
  const press = [...host.querySelectorAll('button')].find((b) => b.textContent === 'Cook This')
  await act(async () => press?.click())
  await act(async () => undefined)
  return host
}

describe('a second "cook this" for the same cooking event', () => {
  it('says it was already cooked, nothing was logged again, and shows what the pantry holds NOW', async () => {
    postCook.mockResolvedValue(cooked(true))
    getPantry.mockResolvedValue({ items: [butter(440)], count: 1 }) // not what the first receipt said

    const page = await cookOnce()

    const text = page.querySelector('[data-testid="already-cooked"]')?.textContent ?? ''
    expect(text).toContain('You already cooked this: Hotpot, 2 servings on 2026-12-29')
    expect(text).toContain('Nothing was logged again and nothing more was taken off your pantry')
    expect(page.querySelector('[data-testid="pantry-now"]')?.textContent).toContain(
      'Butter: 440 g left of 500 g',
    )
  })

  it('never replays the first cook as if it had just happened', async () => {
    postCook.mockResolvedValue(cooked(true))
    getPantry.mockResolvedValue({ items: [butter(475)], count: 1 })

    const page = await cookOnce()

    expect(page.textContent).not.toContain(RECEIPT_TEXT)
    expect(page.textContent).not.toContain('Pantry updated')
    expect(page.querySelector('[data-testid="cook-receipt"]')).toBeNull()
  })

  it('says so, and does not pretend, when the pantry cannot be read', async () => {
    postCook.mockResolvedValue(cooked(true))
    getPantry.mockRejectedValue(new Error('down'))

    const page = await cookOnce()

    expect(page.textContent).toContain('You already cooked this')
    expect(page.textContent).toContain('could not be read just now')
    expect(page.querySelector('[data-testid="pantry-now"]')).toBeNull()
  })

  it('says the rating just chosen was not recorded, when it differs from the meal’s', async () => {
    postCook.mockResolvedValue(cooked(true, 3))
    getPantry.mockResolvedValue({ items: [], count: 0 })
    host = document.createElement('div')
    document.body.append(host)
    root = createRoot(host)
    await act(async () =>
      root?.render(
        <CookThis recipeId="r1" defaultServings={2} cuisine={null} idempotencyKey="k" />,
      ),
    )
    await act(async () =>
      [...(host as HTMLElement).querySelectorAll('button')]
        .find((b) => b.textContent === '5')
        ?.click(),
    )
    await act(async () =>
      [...(host as HTMLElement).querySelectorAll('button')]
        .find((b) => b.textContent === 'Cook This')
        ?.click(),
    )
    await act(async () => undefined)

    expect((host as HTMLElement).textContent).toContain('rating you just chose was not recorded')
  })
})

describe('a genuine cook is not touched by that', () => {
  it('shows the receipt, as ever, and does not ask the pantry', async () => {
    postCook.mockResolvedValue(cooked(false))

    const page = await cookOnce()

    expect(page.querySelector('[data-testid="already-cooked"]')).toBeNull()
    expect(page.querySelector('[data-testid="cook-receipt"]')?.textContent).toContain('Butter')
    expect(page.textContent).toContain('Logged Hotpot')
    expect(getPantry).not.toHaveBeenCalled()
  })
})

describe('cooking what the pantry cannot supply', () => {
  async function mountWith(missing: string[]): Promise<HTMLElement> {
    host = document.createElement('div')
    document.body.append(host)
    root = createRoot(host)
    await act(async () =>
      root?.render(
        <CookThis
          recipeId="r1"
          defaultServings={2}
          cuisine={null}
          idempotencyKey="k"
          missingNames={missing}
          missingSubject="recipe"
        />,
      ),
    )
    return host
  }

  it('says what is missing BEFORE the Cook button', async () => {
    const page = await mountWith(['flour', 'eggs'])
    const warning = page.querySelector('[data-testid="cook-missing-warning"]')
    expect(warning?.textContent).toContain('This recipe is missing 2 items (flour, eggs)')
    const button = [...page.querySelectorAll('button')].find((b) => b.textContent === 'Cook This')
    expect(warning?.compareDocumentPosition(button as Node)).toBe(Node.DOCUMENT_POSITION_FOLLOWING)
  })

  it('says nothing when nothing is missing', async () => {
    const page = await mountWith([])
    expect(page.querySelector('[data-testid="cook-missing-warning"]')).toBeNull()
  })

  it('does not claim a deduction that did not happen', async () => {
    postCook.mockResolvedValue({ ...cooked(false), deducted: [], skipped: [] })
    host = document.createElement('div')
    document.body.append(host)
    root = createRoot(host)
    await act(async () =>
      root?.render(
        <CookThis
          recipeId="r1"
          defaultServings={2}
          cuisine={null}
          idempotencyKey="k"
          missingNames={['flour']}
        />,
      ),
    )
    const press = [...host.querySelectorAll('button')].find((b) => b.textContent === 'Cook This')
    await act(async () => press?.click())
    await act(async () => undefined)
    const line = host.querySelector('[data-testid="cook-honest-line"]')?.textContent ?? ''
    expect(line).toContain('Nothing came off your pantry')
    expect(line).toContain('It was missing flour')
    expect(host.querySelector('[data-testid="cook-receipt"]')).toBeNull()
  })

  it('adds no extra line to a cook that took things off the pantry and missed nothing', async () => {
    postCook.mockResolvedValue(cooked(false))
    const page = await cookOnce()
    expect(page.querySelector('[data-testid="cook-honest-line"]')).toBeNull()
  })
})

describe('cooking a recipe that is mostly missing', () => {
  const names = (n: number): string[] => Array.from({ length: n }, (_, i) => `thing ${i + 1}`)
  async function mountMissing(missing: number, total: number | undefined): Promise<HTMLElement> {
    host = document.createElement('div')
    document.body.append(host)
    root = createRoot(host)
    await act(async () =>
      root?.render(
        <CookThis
          recipeId="r1"
          defaultServings={2}
          cuisine={null}
          idempotencyKey="k"
          missingNames={names(missing)}
          ingredientCount={total}
        />,
      ),
    )
    return host
  }
  const button = (page: HTMLElement, label: string): HTMLButtonElement | undefined =>
    [...page.querySelectorAll('button')].find((b) => b.textContent === label)

  it('a few missing: a plain warning that says how many of how many, and Cook goes straight through', async () => {
    postCook.mockResolvedValue({ ...cooked(false), deducted: [], skipped: [] })
    const page = await mountMissing(3, 11)
    expect(page.querySelector('[data-testid="cook-missing-warning"]')?.textContent).toContain(
      'missing 3 of 11 ingredients',
    )
    await act(async () => button(page, 'Cook This')?.click())
    expect(page.querySelector('[data-testid="cook-confirm"]')).toBeNull()
    expect(postCook).toHaveBeenCalledTimes(1)
  })

  it('more than half missing: asks "cook anyway?" first and logs nothing until the answer is yes', async () => {
    postCook.mockResolvedValue({ ...cooked(false), deducted: [], skipped: [] })
    const page = await mountMissing(9, 11)
    await act(async () => button(page, 'Cook This')?.click())

    const confirm = page.querySelector('[data-testid="cook-confirm"]')
    expect(confirm?.textContent).toContain('You are missing 9 of 11 ingredients. Cook anyway?')
    expect(postCook).not.toHaveBeenCalled()

    await act(async () => button(page, 'Cook anyway')?.click())
    await act(async () => undefined)
    expect(postCook).toHaveBeenCalledTimes(1)
    expect(page.querySelector('[data-testid="cook-honest-line"]')?.textContent).toContain(
      'Nothing came off your pantry',
    )
  })

  it('never refuses: "Not yet" goes back to the form and Cook is still available', async () => {
    const page = await mountMissing(9, 11)
    await act(async () => button(page, 'Cook This')?.click())
    await act(async () => button(page, 'Not yet')?.click())
    expect(page.querySelector('[data-testid="cook-confirm"]')).toBeNull()
    expect(button(page, 'Cook This')).toBeDefined()
    expect(postCook).not.toHaveBeenCalled()
  })

  it('exactly half missing is not "mostly": the bar is MORE than half, the matcher’s own 0.5 floor', async () => {
    postCook.mockResolvedValue({ ...cooked(false), deducted: [], skipped: [] })
    const page = await mountMissing(5, 10)
    await act(async () => button(page, 'Cook This')?.click())
    expect(page.querySelector('[data-testid="cook-confirm"]')).toBeNull()
    expect(postCook).toHaveBeenCalledTimes(1)
  })

  it('without a total there is nothing to take a share of: the warning stands alone, as before', async () => {
    postCook.mockResolvedValue({ ...cooked(false), deducted: [], skipped: [] })
    const page = await mountMissing(9, undefined)
    expect(page.querySelector('[data-testid="cook-missing-warning"]')?.textContent).toContain(
      'missing 9 items',
    )
    await act(async () => button(page, 'Cook This')?.click())
    expect(page.querySelector('[data-testid="cook-confirm"]')).toBeNull()
  })
})
