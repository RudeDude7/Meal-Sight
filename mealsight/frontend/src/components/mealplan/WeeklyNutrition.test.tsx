import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, describe, expect, it } from 'vitest'

import { WeeklyNutrition } from '@/components/mealplan/WeeklyNutrition'
import type { MealPlanNutritionSummary } from '@/types/mealPlan'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const hosts: HTMLElement[] = []
function render(summary: MealPlanNutritionSummary): HTMLElement {
  const host = document.createElement('div')
  document.body.append(host)
  hosts.push(host)
  act(() => createRoot(host).render(<WeeklyNutrition summary={summary} />))
  return host
}
afterEach(() => hosts.splice(0).forEach((h) => h.remove()))

const base: MealPlanNutritionSummary = {
  total_calories: 2600,
  total_protein_g: 120,
  total_carbs_g: 300,
  total_fat_g: 90,
  total_fiber_g: 30,
  total_sodium_mg: 4000,
  days_with_nutrition: 5,
  days_total: 5,
  coverage_note: 'note',
  eating_days: 5,
  cooking_days: 4,
  complete_days: 5,
  days: [],
}

describe('WeeklyNutrition', () => {
  it('shows totals for a complete week, per person, with the cook and eating-day counts', () => {
    const host = render({ ...base, confidence: 'complete' })
    expect(host.textContent).toContain('2600')
    expect(host.textContent).toContain('5 eating days from 4 cooks')
    expect(host.textContent).not.toContain('≥')
  })

  it('says "1 eating day from 1 cook" for a one-day plan, not "1 eating days from 1 cooks"', () => {
    const host = render({ ...base, confidence: 'complete', eating_days: 1, cooking_days: 1 })
    expect(host.textContent).toContain('1 eating day from 1 cook.')
    expect(host.textContent).not.toContain('1 eating days')
    expect(host.textContent).not.toContain('1 cooks')
  })

  it('marks a partial week "at least" on every figure', () => {
    const host = render({ ...base, confidence: 'partial', complete_days: 4 })
    expect(host.textContent).toContain('at least')
    expect(host.textContent).toContain('≥ 2600')
  })

  it('shows NO weekly total for a poor week, only the average of the complete days, labelled', () => {
    const host = render({
      ...base,
      confidence: 'poor',
      complete_days: 2,
      coverage_note:
        'Not enough data for a weekly figure: only 2 of 5 eating days have full ingredient data.',
      average_per_complete_day: {
        calories: 650,
        protein_g: 30,
        carbs_g: 80,
        fat_g: 20,
        fiber_g: 6,
        sodium_mg: 900,
      },
    })
    expect(host.textContent).not.toContain('2600')
    expect(host.textContent).toContain('not enough data')
    expect(host.querySelector('[data-testid="nutrition-average"]')?.textContent).toContain(
      'over the 2 complete days only',
    )
    expect(host.textContent).toContain('650')
  })

  it('shows nothing numeric at all for a poor week with no complete day', () => {
    const host = render({
      ...base,
      confidence: 'poor',
      complete_days: 0,
      average_per_complete_day: null,
    })
    expect(host.querySelector('[data-testid="nutrition-average"]')).toBeNull()
    expect(host.textContent).not.toContain('2600')
  })

  it('lists the incomplete days, naming leftovers', () => {
    const host = render({
      ...base,
      confidence: 'partial',
      days: [
        { date: '2026-12-15', recipe_name: 'Soup', leftover: true, coverage_pct: 40 },
        { date: '2026-12-16', recipe_name: 'Stew', leftover: false, coverage_pct: null },
        { date: '2026-12-17', recipe_name: 'Rice', leftover: false, coverage_pct: 100 },
      ],
    })
    const text = host.querySelector('[data-testid="nutrition-thin-days"]')?.textContent ?? ''
    expect(text).toContain('Soup (leftovers): 40% of ingredients have data')
    expect(text).toContain('Stew: no nutrition data')
    expect(text).not.toContain('Rice')
  })

  it('still reads a plan stored before coverage was recorded', () => {
    const host = render({
      ...base,
      days: undefined,
      eating_days: undefined,
      cooking_days: undefined,
    })
    expect(host.textContent).toContain('2600')
  })

  it('says, in words, why a day has no figure, and offers no weekly total when most days have none', () => {
    const reason =
      "No nutrition figure for this recipe: chicken legs, onions and carrots couldn't be measured, and a total without the main ingredients would not describe the dish."
    const host = render({
      ...base,
      confidence: 'poor',
      complete_days: 1,
      no_figure_days: 2,
      coverage_note: 'Not enough data for a weekly figure.',
      average_per_complete_day: { calories: 600 },
      days: [
        {
          date: '2026-12-28',
          recipe_name: 'Rosol',
          leftover: false,
          coverage_pct: null,
          withheld_reason: reason,
        },
        { date: '2026-12-29', recipe_name: 'Pasta', leftover: false, coverage_pct: 100 },
      ],
    })
    expect(host.querySelector('[data-testid="nutrition-thin-days"]')?.textContent).toContain(
      "chicken legs, onions and carrots couldn't be measured",
    )
    expect(host.querySelector('[data-testid="nutrition-thin-days"]')?.textContent).not.toContain(
      '%',
    )
    expect(host.textContent).not.toContain('≥')
    expect(host.querySelector('[data-testid="nutrition-average"]')).not.toBeNull()
  })
})
