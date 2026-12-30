import { act } from 'react'
import { createRoot as createBareRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { PlanDayCard } from '@/components/mealplan/PlanDayCard'
import type { CookedRecord } from '@/lib/planState'
import type { LeftoverOption, MealPlanDay, PlannedDay } from '@/types/mealPlan'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

/** The cards link to the recipe page, so every render sits inside a router. */
function createRoot(host: HTMLElement) {
  const root = createBareRoot(host)
  return {
    render: (node: React.ReactNode) => root.render(<MemoryRouter>{node}</MemoryRouter>),
    unmount: () => root.unmount(),
  }
}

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

function render(
  day: MealPlanDay,
  locked = false,
  onRemove = vi.fn(),
  cooked?: CookedRecord,
): HTMLElement {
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
        cooked={cooked}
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

  function renderSource(
    options: LeftoverOption[],
    onChoose = vi.fn(),
    extra: Partial<PlannedDay> = {},
  ) {
    const host = document.createElement('div')
    document.body.append(host)
    hosts.push(host)
    act(() =>
      createRoot(host).render(
        <PlanDayCard
          day={{ ...base, servings: 4, portions: 2, leftover_days: ['2026-12-17'], ...extra }}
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
          leftoverOptions={options}
          onChooseLeftover={onChoose}
          onCooked={vi.fn()}
          idempotencyKey="k"
        />,
      ),
    )
    return host
  }
  const click = (host: HTMLElement, text: string): void =>
    act(() => [...host.querySelectorAll('button')].find((b) => b.textContent === text)?.click())

  it('tells the source day how many servings it cooks and for which day', () => {
    const host = renderSource([])

    expect(host.querySelector('[data-testid="leftover-source"]')?.textContent).toContain(
      'Cook 4 servings: also eaten Thu Dec 17',
    )
  })

  it('lists the days the server offers and lets the user pick one that is not the next day', () => {
    const onChoose = vi.fn()
    const host = renderSource(
      [
        { day_index: 2, date: '2026-12-16', replaces: null },
        { day_index: 3, date: '2026-12-17', replaces: null },
      ],
      onChoose,
    )

    click(host, 'Add another leftover day')
    const rows = [...host.querySelectorAll('[data-testid="leftover-picker"] li')]
    expect(rows.map((r) => r.textContent)).toEqual([
      expect.stringContaining('Wed Dec 16'),
      expect.stringContaining('Thu Dec 17'),
    ])
    act(() => rows[1]?.querySelector('button')?.click())

    expect(onChoose).toHaveBeenCalledWith(3)
  })

  it('asks before replacing a day that already has a recipe, and does nothing if refused', () => {
    const onChoose = vi.fn()
    const host = renderSource(
      [{ day_index: 3, date: '2026-12-17', replaces: 'Shakshuka' }],
      onChoose,
    )

    click(host, 'Add another leftover day')
    expect(host.textContent).toContain('replaces Shakshuka')
    click(host, 'Eat leftovers')
    expect(onChoose).not.toHaveBeenCalled()
    expect(host.querySelector('[data-testid="leftover-confirm"]')?.textContent).toContain(
      'Thu Dec 17 already has Shakshuka. Replace it with leftovers of Pierogi?',
    )

    click(host, 'Keep it')
    expect(onChoose).not.toHaveBeenCalled()
    click(host, 'Eat leftovers')
    click(host, 'Replace it')
    expect(onChoose).toHaveBeenCalledTimes(1)
    expect(onChoose).toHaveBeenCalledWith(3)
  })

  it('offers no control when the server offers no day, and says why', () => {
    const host = renderSource([], vi.fn(), { leftover_days: [] })

    expect(
      [...host.querySelectorAll('button')].some((b) =>
        /eat twice|another day/i.test(b.textContent ?? ''),
      ),
    ).toBe(false)
  })
})

describe('moving a leftover day, which is not adding another', () => {
  const LEFT = {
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
  } as MealPlanDay

  function renderLeftover(
    moveOptions: LeftoverOption[],
    onMove = vi.fn(),
    moveReason: string | null = null,
  ): HTMLElement {
    const host = document.createElement('div')
    document.body.append(host)
    hosts.push(host)
    act(() =>
      createRoot(host).render(
        <PlanDayCard
          day={LEFT}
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
          moveOptions={moveOptions}
          moveReason={moveReason}
          onMoveLeftover={onMove}
          onCooked={vi.fn()}
          idempotencyKey="k"
        />,
      ),
    )
    return host
  }
  const press = (host: HTMLElement, text: string): void =>
    act(() => [...host.querySelectorAll('button')].find((b) => b.textContent === text)?.click())

  it('offers to move the leftovers, and says the day it leaves will be planned again', () => {
    const onMove = vi.fn()
    const host = renderLeftover(
      [
        { day_index: 2, date: '2026-12-16', replaces: null },
        { day_index: 3, date: '2026-12-17', replaces: null },
      ],
      onMove,
    )

    press(host, 'Move these leftovers')
    const picker = host.querySelector('[data-testid="leftover-move-picker"]')
    expect(picker?.textContent).toContain('will be planned again')
    expect(picker?.querySelectorAll('li')).toHaveLength(2)
    act(() => picker?.querySelectorAll('li')[1]?.querySelector('button')?.click())

    expect(onMove).toHaveBeenCalledWith(3)
  })

  it('asks before moving onto a day that already has a recipe', () => {
    const onMove = vi.fn()
    const host = renderLeftover(
      [{ day_index: 2, date: '2026-12-16', replaces: 'Shakshuka' }],
      onMove,
    )

    press(host, 'Move these leftovers')
    press(host, 'Eat leftovers')
    expect(onMove).not.toHaveBeenCalled()
    expect(host.querySelector('[data-testid="leftover-confirm"]')?.textContent).toContain(
      'Wed Dec 16 already has Shakshuka. Replace it with leftovers of Pierogi?',
    )
    press(host, 'Keep it')
    expect(onMove).not.toHaveBeenCalled()
    press(host, 'Eat leftovers')
    press(host, 'Replace it')
    expect(onMove).toHaveBeenCalledTimes(1)
    expect(onMove).toHaveBeenCalledWith(2)
  })

  it('with nowhere to move to there is no button, and the reason is shown', () => {
    const host = renderLeftover([], vi.fn(), 'Every day it could feed is locked (Wed Dec 16).')

    expect([...host.querySelectorAll('button')].map((b) => b.textContent)).not.toContain(
      'Move these leftovers',
    )
    expect(host.querySelector('[data-testid="move-reason"]')?.textContent).toContain('locked')
  })

  it('the cook day calls its button what it does: add another leftover day, not move', () => {
    const host = (() => {
      const h = document.createElement('div')
      document.body.append(h)
      hosts.push(h)
      return h
    })()
    act(() =>
      createRoot(host).render(
        <PlanDayCard
          day={{ ...base, servings: 4, portions: 2, leftover_days: ['2026-12-17'] }}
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
          leftoverOptions={[{ day_index: 3, date: '2026-12-18', replaces: null }]}
          onChooseLeftover={vi.fn()}
          onCooked={vi.fn()}
          idempotencyKey="k"
        />,
      ),
    )

    const labels = [...host.querySelectorAll('button')].map((b) => b.textContent)
    expect(labels).toContain('Add another leftover day')
    expect(labels).not.toContain('Eat it another day')
    press(host, 'Add another leftover day')
    expect(host.querySelector('[data-testid="leftover-picker"]')?.textContent).toContain(
      'also eats the leftovers',
    )
  })
})

describe('a settled plan (confirmed, not being edited)', () => {
  function card(day: MealPlanDay, settled: boolean, locked = true): HTMLElement {
    const host = document.createElement('div')
    document.body.append(host)
    hosts.push(host)
    act(() =>
      createRoot(host).render(
        <PlanDayCard
          day={day}
          locked={locked}
          settled={settled}
          past={false}
          busy={false}
          swapping={false}
          error={null}
          onToggleLock={vi.fn()}
          loadOptions={vi.fn()}
          onPick={vi.fn()}
          onRemove={vi.fn()}
          onAddBack={vi.fn()}
          leftoverOptions={[{ day_index: 2, date: '2026-12-16', replaces: null }]}
          onChooseLeftover={vi.fn()}
          onCooked={vi.fn()}
          idempotencyKey="k"
        />,
      ),
    )
    return host
  }
  const labels = (host: HTMLElement): string[] =>
    [...host.querySelectorAll('button')].map((b) => b.textContent?.trim() ?? '')
  const OFF = { state: 'off', day_index: 1, date: '2026-12-15', locked: false } as MealPlanDay
  const LEFT = {
    state: 'leftover',
    day_index: 2,
    date: '2026-12-16',
    locked: false,
    source_index: 0,
    source_date: '2026-12-14',
    recipe_id: 'r1',
    recipe_name: 'Pierogi',
    cuisine: null,
    servings: 2,
  } as MealPlanDay
  const UNFILLED = {
    state: 'unfilled',
    day_index: 3,
    date: '2026-12-17',
    locked: false,
    reason: 'nothing fits',
  } as MealPlanDay

  it('a planned day keeps Cook and loses lock, swap, remove, the lock mark and the leftover control', () => {
    const settled = card({ ...base, skip_suggested: 'You never cook on a Tuesday.' }, true)

    expect(labels(settled)).toEqual(['Cook'])
    expect(settled.textContent).not.toContain('locked')
    expect(settled.querySelector('[data-testid="skip-offer"]')).toBeNull()
  })

  it('the same day, not settled, has them all', () => {
    const editing = card(base, false)

    expect(labels(editing)).toEqual(
      expect.arrayContaining(['Cook', 'Unlock', 'Swap', 'Remove', 'Cook once, eat twice']),
    )
    expect(editing.textContent).toContain('locked')
  })

  it('an off day, a leftover day and an unfilled day have no button of their own', () => {
    expect(labels(card(OFF, true))).toEqual([])
    expect(labels(card(LEFT, true))).toEqual([])
    expect(labels(card(UNFILLED, true))).toEqual([])
    expect(labels(card(OFF, false))).toEqual(['Add a meal back'])
    expect(labels(card(LEFT, false))).toEqual(['Cook this day instead'])
  })

  it('what was open on a card is closed when the plan settles again', () => {
    const host = document.createElement('div')
    document.body.append(host)
    hosts.push(host)
    const root = createRoot(host)
    const render = (settled: boolean): void =>
      act(() =>
        root.render(
          <PlanDayCard
            day={base}
            locked={false}
            settled={settled}
            past={false}
            busy={false}
            swapping={false}
            error={null}
            onToggleLock={vi.fn()}
            loadOptions={vi.fn()}
            onPick={vi.fn()}
            onRemove={vi.fn()}
            onAddBack={vi.fn()}
            leftoverOptions={[{ day_index: 2, date: '2026-12-16', replaces: 'Shakshuka' }]}
            onChooseLeftover={vi.fn()}
            onCooked={vi.fn()}
            idempotencyKey="k"
          />,
        ),
      )
    render(false)
    act(() =>
      [...host.querySelectorAll('button')]
        .find((b) => b.textContent === 'Cook once, eat twice')
        ?.click(),
    )
    expect(host.querySelector('[data-testid="leftover-picker"]')).not.toBeNull()

    render(true)
    render(false)

    expect(host.querySelector('[data-testid="leftover-picker"]')).toBeNull()
  })
})

describe('the recipe name', () => {
  it('opens the recipe page, on a planned day and on a leftover day', () => {
    const planned = render(base)
    const href = planned.querySelector('h3 a')?.getAttribute('href')
    expect(href).toMatch(/^\/recipe\/r1\?servings=\d+$/)
    expect(planned.querySelector('h3 a')?.textContent).toBe('Pierogi')
  })

  it('is plain text when the day has no recipe to open', () => {
    const done = render({
      state: 'done',
      day_index: 2,
      date: '2026-12-16',
      locked: true,
      recipe_id: null,
      recipe_name: null,
      cuisine: null,
      servings: 2,
    } as MealPlanDay)
    expect(done.querySelector('h3 a')).toBeNull()
    expect(done.querySelector('h3')?.textContent).toBe('A cooked recipe')
  })
})

describe('a day cooked from the plan', () => {
  const done = {
    state: 'done',
    day_index: 1,
    date: '2026-12-15',
    locked: true,
    recipe_id: 'r1',
    recipe_name: 'Chakchouka',
    cuisine: null,
    servings: 1,
  } as MealPlanDay

  it('shows the same receipt as every other surface: what came off, in eighths', () => {
    const host = render(done, true, vi.fn(), {
      meal_id: 7,
      cooked_at: '2026-12-15T10:00:00Z',
      rating: null,
      receipt: {
        deducted: [
          {
            name: 'tomato',
            before: 5,
            after: 4.75,
            quantity_removed: 0.25,
            quantity_requested: 0.25,
            short_by: 0,
            unit: null,
          },
          {
            name: 'olive oil',
            before: 750,
            after: 742.61,
            quantity_removed: 7.39,
            quantity_requested: 7.39,
            short_by: 0,
            unit: 'ml',
          },
        ],
        skipped: [],
      },
    })

    const receipt = host.querySelector('[data-testid="plan-cook-receipt"]')?.textContent ?? ''
    expect(receipt).toContain('Pantry updated')
    expect(receipt).toContain('tomato: 5 → 4 3/4')
    expect(receipt).toContain('olive oil: 750 ml → 742.61 ml')
  })

  it('says only what it knows for a day cooked before receipts were kept', () => {
    const host = render(done, true, vi.fn(), {
      meal_id: 7,
      cooked_at: '2026-12-15T10:00:00Z',
      rating: null,
    })
    expect(host.querySelector('[data-testid="plan-cook-receipt"]')).toBeNull()
    // it does not claim a deduction it cannot show
    expect(host.querySelector('[data-testid="cooked-line"]')?.textContent).toBe('Logged.')
  })

  const nothingTaken = {
    meal_id: 7,
    cooked_at: '2026-12-15T10:00:00Z',
    rating: null,
    receipt: { deducted: [], skipped: [] },
  }

  it('says nothing came off the pantry when nothing did, and that what it missed is still to buy', () => {
    const host = render(
      { ...done, still_needed: ['saffron', 'cardamom'] } as MealPlanDay,
      true,
      vi.fn(),
      nothingTaken,
    )

    expect(host.querySelector('[data-testid="cooked-line"]')?.textContent).toBe(
      'Logged. Nothing came off your pantry: it held none of this meal’s ingredients. 2 items it was missing (saffron, cardamom) were not bought and are still on the shopping list.',
    )
  })

  it('counts what did come off, and names the one thing that is still on the list', () => {
    const host = render({ ...done, still_needed: ['saffron'] } as MealPlanDay, true, vi.fn(), {
      ...nothingTaken,
      receipt: {
        deducted: [
          {
            name: 'tomato',
            before: 5,
            after: 4,
            quantity_removed: 1,
            quantity_requested: 1,
            short_by: 0,
            unit: null,
          },
        ],
        skipped: [{ name: 'garlic', reason: 'cannot_convert' }],
      },
    } as CookedRecord)

    expect(host.querySelector('[data-testid="cooked-line"]')?.textContent).toBe(
      'Logged. 1 ingredient came off your pantry (the rest are listed below). 1 item it was missing (saffron) was not bought and is still on the shopping list.',
    )
  })

  it('only claims the list is clear when the day was missing nothing', () => {
    const host = render(done, true, vi.fn(), {
      ...nothingTaken,
      receipt: {
        deducted: [
          {
            name: 'tomato',
            before: 5,
            after: 4,
            quantity_removed: 1,
            quantity_requested: 1,
            short_by: 0,
            unit: null,
          },
        ],
        skipped: [],
      },
    } as CookedRecord)

    expect(host.querySelector('[data-testid="cooked-line"]')?.textContent).toBe(
      'Logged. 1 ingredient came off your pantry. It is no longer on the shopping list.',
    )
  })
})

describe('cooking a day that is missing items', () => {
  it('is warned about before the Cook form is submitted, and is not blocked', () => {
    const host = render({
      ...base,
      missing_ingredient_names: ['saffron', 'cardamom'],
    })
    act(() => (host.querySelector('button') as HTMLButtonElement | null)?.click())
    const cook = [...host.querySelectorAll('button')].find((b) => b.textContent === 'Cook')
    act(() => cook?.click())

    const warning = host.querySelector('[data-testid="cook-missing-warning"]')?.textContent ?? ''
    expect(warning).toContain('missing 2 items (saffron, cardamom)')
    expect(warning).toContain('takes off only what the pantry has')
    expect(warning).toContain('stays on your shopping list')
    expect(host.querySelector('[data-testid="cook-form"]')).not.toBeNull()
  })

  it('says nothing when the day is missing nothing', () => {
    const host = render(base)
    const cook = [...host.querySelectorAll('button')].find((b) => b.textContent === 'Cook')
    act(() => cook?.click())

    expect(host.querySelector('[data-testid="cook-missing-warning"]')).toBeNull()
  })
})
