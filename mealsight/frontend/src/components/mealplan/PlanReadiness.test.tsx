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

/**
 * A plan whose days say what its readiness says. The component reads the days (never a stored count), so the
 * fixture has to be made of them: `needs_shopping_days` are planned days the pantry cannot cook, every other
 * planned day can be cooked, and the rest of the five are days off.
 */
function plan(extra: Partial<MealPlanResult>): MealPlanResult {
  const readiness = extra.readiness
  const shopping = new Set(readiness?.needs_shopping_days ?? [])
  const planned = readiness?.planned_days ?? 0
  const days = [0, 1, 2, 3, 4].map((i) =>
    i < planned
      ? {
          state: 'planned',
          locked: false,
          day_index: i,
          date: `2026-12-${15 + i}`,
          can_cook: !shopping.has(i),
        }
      : { state: 'off', locked: false, day_index: i, date: `2026-12-${15 + i}` },
  )
  return { days, total_distinct_ingredients: 27, ...extra } as unknown as MealPlanResult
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

  it('names what runs out, and on which day, in the shortfall note', () => {
    const base = plan({
      readiness: { planned_days: 3, cookable_days: 1, needs_shopping_days: [1, 2] },
    })
    const days = base.days.map((d) =>
      d.day_index === 1 || d.day_index === 2
        ? {
            ...d,
            runs_out: [{ name: 'Eggs', need: 2, left: 0, short_by: 2, unit: null, used_by: [0] }],
          }
        : d,
    ) as MealPlanResult['days']
    const host = render(<PlanReadiness plan={{ ...base, days }} busy={false} {...handlers} />)
    const note = host.querySelector('[data-testid="runs-out"]')?.textContent ?? ''
    expect(note).toContain(
      'Eggs runs out on Wed Dec 16: it needs 2 and 0 are left after Tue Dec 15.',
    )
    expect(note).toContain('Eggs runs out on Thu Dec 17')
    // Nothing short of an ingredient, so buying eggs is the whole of it.
    expect(host.querySelector('[data-testid="shopping-note"]')?.textContent).toContain(
      'All 3 if you buy 1 thing: Eggs.',
    )
  })

  it('says nothing about running out when nothing does', () => {
    const host = render(
      <PlanReadiness
        plan={plan({ readiness: { planned_days: 3, cookable_days: 2, needs_shopping_days: [2] } })}
        busy={false}
        {...handlers}
      />,
    )
    expect(host.querySelector('[data-testid="runs-out"]')).toBeNull()
  })

  it('buys what a day waiting on a purchase will take, though today every other day can be cooked', () => {
    // Day 0 waits on saffron and will take the eggs; day 1 can be cooked today but will not have any.
    const base = plan({
      readiness: { planned_days: 2, cookable_days: 1, needs_shopping_days: [0] },
    })
    const eggs = { name: 'Eggs', need: 2, left: 0, short_by: 2, unit: null, used_by: [0] }
    const days = base.days.map((d) =>
      d.day_index === 1 ? { ...d, runs_out: [], runs_out_when_cooked: [eggs] } : d,
    ) as MealPlanResult['days']
    const unlock = {
      steps: [{ name: 'saffron' }],
      complete: true,
      cookable_after: 1,
      recipes: 1,
    } as unknown as NonNullable<MealPlanResult['readiness']>['unlock']
    const host = render(
      <PlanReadiness
        plan={{
          ...base,
          days,
          readiness: { planned_days: 2, cookable_days: 1, needs_shopping_days: [0], unlock },
        }}
        busy={false}
        {...handlers}
      />,
    )
    const note = host.querySelector('[data-testid="shopping-note"]')?.textContent ?? ''
    expect(note).toContain('All 2 if you buy 2 things: saffron, Eggs.')
    expect(host.querySelector('[data-testid="runs-out"]')?.textContent).toContain(
      'Eggs runs out on Wed Dec 16',
    )
  })
})
