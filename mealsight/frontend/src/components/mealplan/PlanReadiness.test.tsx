import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { PlanReadiness } from '@/components/mealplan/PlanReadiness'
import type { MealPlanResult } from '@/types/mealPlan'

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

const off = { state: 'off', locked: false } as const
function plan(extra: Partial<MealPlanResult>): MealPlanResult {
  return {
    days: [off, off, off, off, off].map((d, i) => ({
      ...d,
      day_index: i,
      date: `2026-12-${15 + i}`,
    })),
    total_distinct_ingredients: 27,
    ...extra,
  } as unknown as MealPlanResult
}

const handlers = { onRelax: vi.fn(), onCookableOnly: vi.fn() }

describe('PlanReadiness', () => {
  it('says nothing about a plan that is complete and cookable', () => {
    const host = render(
      <PlanReadiness
        plan={plan({ readiness: { planned_days: 5, cookable_days: 5, needs_shopping_days: [] } })}
        busy={false}
        {...handlers}
      />,
    )
    expect(host.textContent).toBe('')
  })

  it('says how many days can be cooked now, what to buy for all of them, and offers the smaller plan', () => {
    const host = render(
      <PlanReadiness
        plan={plan({
          readiness: {
            planned_days: 5,
            cookable_days: 3,
            needs_shopping_days: [3, 4],
            unlock: {
              steps: [
                { name: 'saffron', importance: 'critical', unlocks: ['Paella'] },
                { name: 'mace', importance: 'important', unlocks: ['Pie'] },
              ],
              recipes: 2,
              cookable_before: 0,
              cookable_after: 2,
              complete: true,
            },
          },
        })}
        busy={false}
        {...handlers}
      />,
    )
    const text = host.querySelector('[data-testid="shopping-note"]')?.textContent ?? ''
    expect(text).toContain('3 of 5 days can be cooked from what you have')
    expect(text).toContain('All 5 if you buy 2 things: saffron, mace')
    expect(text).toContain('full shopping list below has 27')
    const button = [...host.querySelectorAll('button')].find((b) =>
      b.textContent?.includes('Plan only the 3 days I can cook'),
    )
    act(() => button?.click())
    expect(handlers.onCookableOnly).toHaveBeenCalledOnce()
  })

  it('never claims everything is reachable when the list does not open every recipe', () => {
    const host = render(
      <PlanReadiness
        plan={plan({
          readiness: {
            planned_days: 4,
            cookable_days: 1,
            needs_shopping_days: [1, 2, 3],
            unlock: {
              steps: [{ name: 'saffron', importance: 'critical', unlocks: ['Paella'] }],
              recipes: 3,
              cookable_before: 0,
              cookable_after: 1,
              complete: false,
            },
          },
        })}
        busy={false}
        {...handlers}
      />,
    )
    const text = host.textContent ?? ''
    expect(text).not.toContain('All 4 if you buy')
    expect(text).toContain('would make 1 of 3 cookable; the rest need more')
  })

  it('offers each relaxation for unfilled days and applies the one chosen', () => {
    const relaxation = {
      change: 'Allow recipes of any cooking time',
      kind: 'max_cook_time' as const,
      value: null,
      fills_days: 5,
      of_days: 5,
    }
    const host = render(
      <PlanReadiness
        plan={plan({
          unfilled_days: [{ day_index: 3, date: '2026-12-18' }],
          relaxations: [relaxation],
        })}
        busy={false}
        {...handlers}
      />,
    )
    expect(host.querySelector('[data-testid="unfilled-note"]')?.textContent).toContain(
      'would fill all 5',
    )
    act(() => host.querySelector('button')?.click())
    expect(handlers.onRelax).toHaveBeenCalledWith(relaxation)
  })

  it('says plainly when no single change would help', () => {
    const host = render(
      <PlanReadiness
        plan={plan({ unfilled_days: [{ day_index: 4, date: '2026-12-19' }], relaxations: [] })}
        busy={false}
        {...handlers}
      />,
    )
    expect(host.textContent).toContain('No single change to your settings would fill the rest')
  })
})
