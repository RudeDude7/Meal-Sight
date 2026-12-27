import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it } from 'vitest'

import { MissingAndSubstitutions } from '@/components/recommend/result/MissingAndSubstitutions'
import { PlanShoppingList } from '@/components/mealplan/PlanShoppingList'
import { PlanReadiness } from '@/components/mealplan/PlanReadiness'
import { isShoppable, shoppable, shoppableSections } from '@/lib/assumedAvailable'
import { groceryAsText } from '@/lib/planExport'
import type { MealPlanResult } from '@/types/mealPlan'
import type { GroceryList, GroceryListItem } from '@/types/pantry'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const hosts: HTMLElement[] = []
function render(node: React.ReactNode): HTMLElement {
  const host = document.createElement('div')
  document.body.append(host)
  hosts.push(host)
  act(() => createRoot(host).render(<MemoryRouter>{node}</MemoryRouter>))
  return host
}
afterEach(() => hosts.splice(0).forEach((h) => h.remove()))

const line = (name: string, assumed = false): GroceryListItem => ({
  name,
  quantities: [{ quantity: 2, unit: 'cup' }],
  quantity_text: `2 cups ${name}`,
  needed_for: ['Soup'],
  importance: 'important',
  section: 'other',
  is_staple: false,
  verify_note: null,
  checked: false,
  ...(assumed ? { assumed_available: true } : {}),
})

const list: GroceryList = {
  id: 0,
  status: 'plan',
  created_at: '',
  sections: [
    { section: 'produce', items: [line('leek')] },
    { section: 'other', items: [line('water', true), line('ice', true)] },
  ],
}

/** Every place a person reads or takes away the shopping list, as text, from the same list. */
function everyPath(): Record<string, string> {
  const plan = { days: [], grocery_list: list } as unknown as MealPlanResult
  return {
    planPage: render(
      <PlanShoppingList list={list} alreadyHave={[]} checked={[]} onToggle={() => undefined} />,
    ).textContent,
    // Print is the browser printing that same list component, so it can only differ if the page does.
    copyAsText: groceryAsText(plan, []),
    recommendation: render(
      <MissingAndSubstitutions
        missingIngredients={[
          { name: 'leek', importance: 'important' },
          { name: 'water', importance: 'optional', assumed_available: true },
        ]}
        substitutions={undefined}
        groceryList={list}
      />,
    ).textContent,
  } as Record<string, string>
}

describe('assumed-available lines (water, ice)', () => {
  it('reads one tag: a line is shoppable unless the server tagged it', () => {
    expect(isShoppable(line('leek'))).toBe(true)
    expect(isShoppable(line('water', true))).toBe(false)
    expect(shoppable([line('leek'), line('water', true)]).map((i) => i.name)).toEqual(['leek'])
  })

  it('drops a section left empty', () => {
    expect(shoppableSections(list.sections).map((s) => s.section)).toEqual(['produce'])
  })

  it('hides them from the plan page, the copied text and the recommendation alike', () => {
    for (const [path, text] of Object.entries(everyPath())) {
      expect(text, path).toMatch(/leek/i)
      expect(text, path).not.toMatch(/water|\bice\b/i)
    }
  })

  it('keeps the recommendation’s own missing list free of them too', () => {
    const host = render(
      <MissingAndSubstitutions
        missingIngredients={[
          { name: 'water', importance: 'optional', assumed_available: true },
          { name: 'cold water', importance: 'important', assumed_available: true },
        ]}
        substitutions={undefined}
        groceryList={undefined}
      />,
    )
    expect(host.textContent).toBe('')
  })

  it('does not suggest buying them to cook the plan', () => {
    const plan = {
      days: [
        { state: 'planned', locked: false, day_index: 0, date: '2026-12-21', can_cook: true },
        { state: 'planned', locked: false, day_index: 1, date: '2026-12-22', can_cook: false },
      ],
      readiness: {
        planned_days: 2,
        cookable_days: 1,
        needs_shopping_days: [1],
        unlock: {
          steps: [
            { name: 'water', importance: 'important', assumed_available: true, unlocks: ['Soup'] },
            { name: 'carrot', importance: 'important', unlocks: ['Soup'] },
          ],
          recipes: 1,
          cookable_before: 0,
          cookable_after: 1,
          complete: true,
        },
      },
      total_distinct_ingredients: 2,
    } as unknown as MealPlanResult
    const host = render(
      <PlanReadiness
        plan={plan}
        busy={false}
        onRelax={() => undefined}
        onCookableOnly={() => undefined}
      />,
    )
    const note = host.querySelector('[data-testid="shopping-note"]')?.textContent ?? ''
    expect(note).toContain('carrot')
    expect(note).not.toMatch(/water/i)
  })
})
