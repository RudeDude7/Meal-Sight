import { act } from 'react'
import { createRoot } from 'react-dom/client'
import type { Root } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { RecommendationResult } from '@/types/recommendation'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const checkDislikes = vi.fn()
vi.mock('@/api/profile', () => ({
  checkDislikes: (...args: unknown[]) => checkDislikes(...args) as unknown,
}))

const { NoCookableResult } = await import('@/components/recommend/result/NoCookableResult')
const { GroceryItemRow } = await import('@/components/grocery/GroceryItemRow')

let root: Root | undefined
let container: HTMLElement | undefined
beforeEach(() => {
  // Braces matter: returning the mock from a beforeEach makes vitest CALL it afterwards, as a cleanup.
  checkDislikes.mockReset()
})
afterEach(() => {
  if (root) act(() => root?.unmount())
  container?.remove()
  root = undefined
  container = undefined
})

async function mount(node: React.ReactNode): Promise<HTMLElement> {
  container = document.createElement('div')
  document.body.appendChild(container)
  root = createRoot(container)
  await act(async () => root?.render(<MemoryRouter>{node}</MemoryRouter>))
  return container
}

const line = (name: string) => ({
  name,
  quantities: [],
  needed_for: [],
  importance: 'important' as const,
  section: 'produce' as const,
  is_staple: false,
  verify_note: null,
  checked: false,
})

describe('the dislike mark on a shopping list', () => {
  it('marks a disliked ingredient on the closest-match list and keeps the line', async () => {
    checkDislikes.mockResolvedValue({ disliked: ['cilantro'], note: 'x' })
    const result = {
      top_recommendation: { available: false, explanation: 'The closest is Chickpea Fajitas.' },
      grocery_list: {
        sections: [{ section: 'produce', items: [line('red onion'), line('cilantro')] }],
      },
    } as unknown as RecommendationResult
    const el = await mount(<NoCookableResult result={result} />)
    expect(checkDislikes).toHaveBeenCalledWith(['red onion', 'cilantro'], [], expect.anything())
    const marks = [...el.querySelectorAll('[data-testid="dislike-mark"]')]
    expect(marks).toHaveLength(1)
    expect(marks[0]?.parentElement?.textContent).toBe(
      'cilantro (you have this marked as a dislike)',
    )
    expect(el.textContent).toContain('red onion')
  })

  it('marks nothing when the server names nothing', async () => {
    checkDislikes.mockResolvedValue({ disliked: [], note: 'x' })
    const result = {
      top_recommendation: { available: false, explanation: 'x' },
      grocery_list: { sections: [{ section: 'produce', items: [line('cilantro')] }] },
    } as unknown as RecommendationResult
    const el = await mount(<NoCookableResult result={result} />)
    expect(el.querySelector('[data-testid="dislike-mark"]')).toBeNull()
    expect(el.textContent).toContain('cilantro')
  })

  it('marks nothing, and still shows every line, when the check cannot be reached', async () => {
    checkDislikes.mockImplementation(() => Promise.reject(new Error('down')))
    const result = {
      top_recommendation: { available: false, explanation: 'x' },
      grocery_list: {
        sections: [{ section: 'produce', items: [line('cilantro'), line('red onion')] }],
      },
    } as unknown as RecommendationResult
    const el = await mount(<NoCookableResult result={result} />)
    expect(checkDislikes).toHaveBeenCalled()
    expect(el.querySelector('[data-testid="dislike-mark"]')).toBeNull()
    expect(el.textContent).toContain('cilantro')
    expect(el.textContent).toContain('red onion')
  })

  it('a Grocery-page row says so too', async () => {
    const el = await mount(
      <ul>
        <GroceryItemRow
          item={line('cilantro')}
          checked={false}
          onToggle={() => undefined}
          disliked
        />
        <GroceryItemRow item={line('basil')} checked={false} onToggle={() => undefined} />
      </ul>,
    )
    const rows = el.querySelectorAll('li')
    expect(rows[0]?.textContent).toContain('(you have this marked as a dislike)')
    expect(rows[1]?.textContent).not.toContain('dislike')
  })
})
