import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { PlanShoppingList } from '@/components/mealplan/PlanShoppingList'
import { SharedIngredients } from '@/components/mealplan/SharedIngredients'
import type { GroceryList } from '@/types/pantry'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const hosts: HTMLElement[] = []
function render(node: React.ReactNode): HTMLElement {
  const host = document.createElement('div')
  document.body.append(host)
  hosts.push(host)
  act(() => createRoot(host).render(node))
  return host
}
afterEach(() => hosts.splice(0).forEach((h) => h.remove()))

const item = (name: string, extra: Record<string, unknown> = {}) => ({
  name,
  quantities: [],
  needed_for: ['Pierogi'],
  importance: 'important' as const,
  section: 'dairy' as const,
  is_staple: false,
  verify_note: null,
  checked: false,
  needed_on: ['2026-12-15'],
  ...extra,
})

const LIST: GroceryList = {
  id: 0,
  status: 'plan',
  created_at: '2026-12-13T00:00:00Z',
  sections: [
    {
      section: 'dairy',
      items: [
        item('sour cream', { needed_on: ['2026-12-15', '2026-12-17'] }),
        item('butter', {
          is_staple: true,
          verify_note:
            'Commonly already on hand — verify you are out of butter before buying more.',
          covered_note: 'Covered by the olive oil in your pantry (3:4).',
        }),
      ],
    },
    { section: 'spices', items: [item('baking powder', { section: 'spices' })] },
  ],
}

describe('SharedIngredients', () => {
  it('names the ingredient and every day it serves', () => {
    const host = render(
      <SharedIngredients
        shared={[
          { name: 'parsley', days: ['2026-12-15', '2026-12-17', '2026-12-19'], covered: false },
        ]}
        purchasesSaved={2}
      />,
    )
    expect(host.querySelector('[data-testid="shared-row"]')?.textContent).toBe(
      'parsleyTue Dec 15 · Thu Dec 17 · Sat Dec 19',
    )
    expect(host.querySelector('[data-testid="shared-summary"]')?.textContent).toContain(
      'saves 2 purchases',
    )
  })

  it('says so, plainly, when nothing is shared', () => {
    const host = render(<SharedIngredients shared={[]} purchasesSaved={0} />)
    expect(host.querySelector('[data-testid="shared-none"]')).not.toBeNull()
    expect(host.querySelector('[data-testid="shared-row"]')).toBeNull()
  })
})

describe('PlanShoppingList', () => {
  it('groups by store section and says which days each line serves', () => {
    const host = render(
      <PlanShoppingList list={LIST} alreadyHave={[]} checked={[]} onToggle={() => {}} />,
    )
    const headings = [...host.querySelectorAll('h3')].map((h) => h.textContent)
    expect(headings).toEqual(['dairy', 'spices'])
    expect(host.textContent).toContain('Tue Dec 15 · Thu Dec 17')
  })

  it('keeps the staple verify note and the covered-by note on the same line', () => {
    const host = render(
      <PlanShoppingList list={LIST} alreadyHave={[]} checked={[]} onToggle={() => {}} />,
    )
    expect(host.textContent).toContain('verify you are out of butter')
    expect(host.textContent).toContain('Covered by the olive oil in your pantry')
  })

  it('lines are checkable, and the count follows', () => {
    const onToggle = vi.fn()
    const host = render(
      <PlanShoppingList list={LIST} alreadyHave={[]} checked={['butter']} onToggle={onToggle} />,
    )
    expect(host.textContent).toContain('1 of 3 ticked off')
    act(() => {
      ;(host.querySelector('[aria-label="Checked off: sour cream"]') as HTMLInputElement).click()
    })
    expect(onToggle).toHaveBeenCalledWith('sour cream')
  })

  it('lists what the pantry already covers separately, with the days that use it', () => {
    const host = render(
      <PlanShoppingList
        list={LIST}
        alreadyHave={[{ name: 'onion', days: ['2026-12-15', '2026-12-16'] }]}
        checked={[]}
        onToggle={() => {}}
      />,
    )
    const have = host.querySelector('[data-testid="already-have"]')
    expect(have?.textContent).toContain('You already have 1')
    expect(have?.textContent).toContain('onionTue Dec 15 · Wed Dec 16')
    // it is not inside the need-to-buy sections
    expect([...host.querySelectorAll('h3')].map((h) => h.textContent)).not.toContain('onion')
  })

  it('says when nothing needs buying', () => {
    const host = render(
      <PlanShoppingList list={null} alreadyHave={[]} checked={[]} onToggle={() => {}} />,
    )
    expect(host.textContent).toContain('Nothing: your pantry covers every planned day')
  })
})
