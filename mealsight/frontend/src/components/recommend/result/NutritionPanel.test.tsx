import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, describe, expect, it } from 'vitest'

import { NutritionPanel } from '@/components/recommend/result/NutritionPanel'
import type { NutritionResult } from '@/types/recipe'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const hosts: HTMLElement[] = []
function render(nutrition: NutritionResult): HTMLElement {
  const host = document.createElement('div')
  document.body.append(host)
  hosts.push(host)
  act(() => createRoot(host).render(<NutritionPanel nutrition={nutrition} />))
  return host
}
afterEach(() => hosts.splice(0).forEach((h) => h.remove()))

const shown: NutritionResult = {
  recipe_id: '1',
  servings: 1,
  calories: 412.5,
  protein_g: 30,
  carbs_g: 40,
  fat_g: 12,
  fiber_g: 5,
  sodium_mg: 600,
  ingredients_covered: 9,
  ingredients_total: 10,
  coverage_pct: 90,
  tags: ['high_protein'],
  coverage_note: 'Nutrition calculated from 9 of 10 ingredients (90% coverage).',
  lower_bound: true,
}

describe('NutritionPanel', () => {
  it('reads every figure as "at least" when only some of the ingredients were counted', () => {
    const host = render(shown)
    expect(host.querySelectorAll('[data-testid="at-least"]')).toHaveLength(6)
    expect(host.querySelector('dl')?.textContent).toContain('at least412.5')
    expect(host.textContent).toContain('412.5')
    expect(host.textContent).toContain('high_protein')
    expect(host.querySelector('[data-testid="nutrition-withheld"]')).toBeNull()
  })

  it('shows no figures at all for a withheld recipe, only which ingredients could not be measured', () => {
    const note =
      "No nutrition figure for this recipe: chicken legs and onions couldn't be measured, and a total without the main ingredients would not describe the dish."
    const host = render({
      ...shown,
      calories: null,
      protein_g: null,
      carbs_g: null,
      fat_g: null,
      fiber_g: null,
      sodium_mg: null,
      withheld: true,
      unmeasured_ingredients: ['Chicken Legs', 'Onions'],
      tags: [],
      coverage_pct: 23.1,
      coverage_note: note,
    })
    const panel = host.querySelector('[data-testid="nutrition-withheld"]')
    expect(panel?.textContent).toContain("chicken legs and onions couldn't be measured")
    expect(host.querySelector('dl')).toBeNull()
    expect(host.textContent).not.toContain('23.1')
    expect(host.textContent).not.toContain('kcal')
  })

  it('reads a full-coverage recipe as plain figures, with no "at least" anywhere', () => {
    const host = render({
      ...shown,
      ingredients_covered: 10,
      coverage_pct: 100,
      lower_bound: false,
      coverage_note: 'Nutrition calculated from all 10 ingredients.',
    })
    expect(host.querySelectorAll('[data-testid="at-least"]')).toHaveLength(0)
    expect(host.textContent).not.toContain('at least')
    expect(host.textContent).toContain('412.5')
  })
})
