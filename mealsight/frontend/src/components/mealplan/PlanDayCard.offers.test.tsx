import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { PlanDayCard } from '@/components/mealplan/PlanDayCard'
import type { MealPlanDay, PlannedDay } from '@/types/mealPlan'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const hosts: HTMLElement[] = []
afterEach(() => hosts.splice(0).forEach((h) => h.remove()))

const base: PlannedDay = {
  state: 'planned',
  day_index: 1,
  date: '2026-12-15',
  locked: false,
  recipe_id: 'r1',
  recipe_name: 'Pierogi',
  cuisine: null,
  protein_type: null,
  servings: 2,
  match_score: 0.8,
  can_cook: true,
  uses_expiring_ingredient_names: [],
  expiring_uses: [],
  missing_ingredient_names: [],
  shared_missing_ingredient_names: [],
  cuisine_repeat_forced: false,
  restriction_conflicts: [],
}

function render(day: MealPlanDay, locked = false, onRemove = vi.fn()): HTMLElement {
  const host = document.createElement('div')
  document.body.append(host)
  hosts.push(host)
  act(() =>
    createRoot(host).render(
      <PlanDayCard
        day={day}
        locked={locked}
        past={false}
        busy={false}
        swapping={false}
        error={null}
        onToggleLock={vi.fn()}
        loadOptions={vi.fn()}
        onPick={vi.fn()}
        onRemove={onRemove}
        onAddBack={vi.fn()}
        onCooked={vi.fn()}
        idempotencyKey="k"
      />,
    ),
  )
  return host
}

describe('a skip offer', () => {
  const offered = {
    ...base,
    skip_suggested: 'You haven’t cooked on a Tuesday in the last 8 weeks.',
  }

  it('is shown with the reason, and accepting it is the existing remove (day off)', () => {
    const onRemove = vi.fn()
    const host = render(offered, false, onRemove)
    expect(host.querySelector('[data-testid="skip-offer"]')?.textContent).toContain('Tuesday')
    const skip = [...host.querySelectorAll('button')].find((b) => b.textContent === 'Skip this day')
    act(() => skip?.click())
    expect(onRemove).toHaveBeenCalledOnce()
  })

  it('is not made for a day the user has locked', () => {
    expect(render(offered, true).querySelector('[data-testid="skip-offer"]')).toBeNull()
  })

  it('is absent when the server made none', () => {
    expect(render(base).querySelector('[data-testid="skip-offer"]')).toBeNull()
  })
})

describe('the other new notes', () => {
  it('says why a recently seen dish was chosen anyway', () => {
    const host = render({ ...base, seen_note: 'You cooked this 2 days ago.' })
    expect(host.querySelector('[data-testid="seen-note"]')?.textContent).toContain(
      'You cooked this 2 days ago. Nothing else fit as well.',
    )
  })

  it('shows a day nothing could fill, with a way to drop it', () => {
    const onRemove = vi.fn()
    const host = render(
      {
        state: 'unfilled',
        day_index: 4,
        date: '2026-12-19',
        locked: false,
        reason: 'No recipe fits.',
      },
      false,
      onRemove,
    )
    expect(host.textContent).toContain('No recipe fits.')
    act(() => host.querySelector('button')?.click())
    expect(onRemove).toHaveBeenCalledOnce()
  })
})

describe('leftovers', () => {
  it('shows a leftover day as nothing to cook, with the honest limit, and converts back with one click', () => {
    const onAddBack = vi.fn()
    const host = document.createElement('div')
    document.body.append(host)
    hosts.push(host)
    act(() =>
      createRoot(host).render(
        <PlanDayCard
          day={{
            state: 'leftover',
            day_index: 1,
            date: '2026-12-15',
            locked: false,
            source_index: 0,
            source_date: '2026-12-14',
            recipe_id: 'r0',
            recipe_name: 'Pierogi',
            cuisine: null,
            servings: 2,
          }}
          locked={false}
          past={false}
          busy={false}
          swapping={false}
          error={null}
          onToggleLock={vi.fn()}
          loadOptions={vi.fn()}
          onPick={vi.fn()}
          onRemove={vi.fn()}
          onAddBack={onAddBack}
          onCooked={vi.fn()}
          idempotencyKey="k"
        />,
      ),
    )
    expect(host.querySelector('[data-testid="leftover-line"]')?.textContent).toContain(
      'Leftovers from Mon Dec 14: nothing to cook, nothing to buy.',
    )
    expect(host.textContent).toContain('nothing will know if the leftovers go uneaten')
    expect(host.querySelector('button[data-testid="cook"]')).toBeNull()
    act(() => host.querySelector('button')?.click())
    expect(onAddBack).toHaveBeenCalledOnce()
  })

  it('tells the source day how many servings it cooks and for which days, and offers the control', () => {
    const onAddLeftover = vi.fn()
    const host = document.createElement('div')
    document.body.append(host)
    hosts.push(host)
    act(() =>
      createRoot(host).render(
        <PlanDayCard
          day={{ ...base, servings: 4, portions: 2, leftover_days: ['2026-12-15'] }}
          locked={false}
          past={false}
          busy={false}
          swapping={false}
          error={null}
          onToggleLock={vi.fn()}
          loadOptions={vi.fn()}
          onPick={vi.fn()}
          onRemove={vi.fn()}
          onAddBack={vi.fn()}
          onAddLeftover={onAddLeftover}
          onCooked={vi.fn()}
          idempotencyKey="k"
        />,
      ),
    )
    expect(host.querySelector('[data-testid="leftover-source"]')?.textContent).toContain(
      'Cook 4 servings: also eaten Tue Dec 15',
    )
    const button = [...host.querySelectorAll('button')].find(
      (b) => b.textContent === 'Eat it another day',
    )
    act(() => button?.click())
    expect(onAddLeftover).toHaveBeenCalledOnce()
  })
})
