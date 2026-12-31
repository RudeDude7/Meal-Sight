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
    expect(host.querySelector('dl')?.textContent).toContain('at least413')
    expect(host.textContent).toContain('413')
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
    expect(host.textContent).toContain('413')
  })
})

describe('an estimate from typical sizes', () => {
  const base = {
    recipe_id: 'r',
    servings: 1,
    calories: 358.2,
    protein_g: 7.7,
    carbs_g: 64.4,
    fat_g: 7.9,
    fiber_g: 8.2,
    sodium_mg: 341.4,
    ingredients_covered: 4,
    ingredients_total: 4,
    coverage_pct: 100,
    tags: [],
    coverage_note:
      'Nutrition calculated from all 4 ingredients. About: onion is counted at a typical size.',
    estimated: true,
    typical_weights: ['onion'],
  }
  function html(nutrition: object): string {
    const host = document.createElement('div')
    document.body.append(host)
    act(() => createRoot(host).render(<NutritionPanel nutrition={nutrition as never} />))
    const out = host.innerHTML
    host.remove()
    return out
  }

  it('says "about" in each figure and names where it comes from', () => {
    const text = html(base)
    expect(text).toContain('about')
    expect(text).toContain('from typical sizes')
    expect(text).not.toContain('at least')
  })

  it('stays a floor when other lines are missing, with ONE hedge per figure, never "at least about"', () => {
    const text = html({ ...base, lower_bound: true, coverage_pct: 60, ingredients_covered: 3 })
    expect(text).toContain('at least')
    expect(text).not.toContain('at least about')
    expect(text).toContain('from typical sizes') // the estimate still has its own stamp
  })

  it('shows calories and sodium as whole numbers and grams to a tenth', () => {
    const text = html({
      ...base,
      estimated: false,
      calories: 187.4,
      protein_g: 12.34,
      sodium_mg: 410.6,
    })
    expect(text).toContain('187<')
    expect(text).toContain('12.3g')
    expect(text).toContain('411mg')
    expect(text).not.toContain('187.4')
  })

  it('says neither for a measured figure', () => {
    const text = html({ ...base, estimated: false, typical_weights: [] })
    expect(text).not.toContain('about')
    expect(text).not.toContain('typical sizes')
  })
})
