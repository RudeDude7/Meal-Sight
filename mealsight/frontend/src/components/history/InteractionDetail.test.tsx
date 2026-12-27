import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import type { Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '@/api/client'
import { InteractionDetail } from '@/components/history/InteractionDetail'
import type { InteractionRecord } from '@/types/profile'
import type { ScaledRecipeResponse } from '@/types/recipe'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const getScaledRecipe = vi.fn()
vi.mock('@/api/recipes', () => ({
  getScaledRecipe: (...args: unknown[]) => getScaledRecipe(...args),
}))

const RESPONSE = `# Pierogi
Steps:
1. Melt.

Ingredient match: 0.7444
Missing: sour cream, baking powder

Why this recipe:
- Ingredients: You have 6 of 9.`

const INTERACTION: InteractionRecord = {
  id: 704,
  created_at: '2026-12-13T16:35:06',
  trace_id: 't',
  modalities: ['text'],
  text_input: 'something quick',
  voice_transcript: null,
  ingredients_summary: null,
  merged_constraints: { servings: 2, dietary_restrictions: ['vegetarian'] },
  recommended_recipe_id: '53019',
  recommended_recipe_name: 'Pierogi',
  any_cookable: true,
  top_match_score: 0.7444,
  final_response: RESPONSE,
}

const RECREATED: ScaledRecipeResponse = {
  recipe: {
    id: '53019',
    name: 'Pierogi',
    cuisine: 'Polish',
    meal_type: null,
    cook_time_minutes: 19,
    difficulty: null,
    servings_base: 4,
    dietary_tags: [],
    ingredients: [],
    steps: ['Melt the butter.', 'Cook the onion.'],
    image_url: null,
  },
  scaled: {
    id: '53019',
    name: 'Pierogi',
    original_servings: 4,
    target_servings: 2,
    scale_factor: 0.5,
    ingredients: [
      { name: 'Butter', quantity_display: '1', unit: null, importance: 'important' },
      { name: 'Flour', quantity_display: '1 1/2', unit: 'cup', importance: 'important' },
    ],
    cook_time_minutes: 19,
    cook_time_adjusted: false,
    cook_time_note: null,
  },
  nutrition: null,
}

let root: Root | undefined
let container: HTMLElement | undefined

async function open(interaction: InteractionRecord): Promise<HTMLElement> {
  container = document.createElement('div')
  document.body.append(container)
  root = createRoot(container)
  await act(async () => {
    root?.render(
      <MemoryRouter>
        <InteractionDetail interaction={interaction} />
      </MemoryRouter>,
    )
  })
  return container
}

function section(host: HTMLElement, name: string): HTMLElement | null {
  return host.querySelector(`section[aria-label="${name}"]`)
}

beforeEach(() => {
  getScaledRecipe.mockReset()
})
afterEach(() => {
  if (root) act(() => root?.unmount())
  container?.remove()
  root = undefined
  container = undefined
})

describe('InteractionDetail', () => {
  it('keeps what was recorded and what was rebuilt in separately labelled sections', async () => {
    getScaledRecipe.mockResolvedValue(RECREATED)
    const host = await open(INTERACTION)

    const recorded = section(host, 'As recorded')
    expect(recorded?.textContent).toContain('74%')
    expect(recorded?.textContent).toContain('Missing: sour cream, baking powder')
    expect(recorded?.textContent).toContain('Why this recipe')
    expect(recorded?.textContent).toContain('2 servings · vegetarian')

    const recreated = section(host, 'Recreated')
    expect(recreated?.textContent).toContain('Melt the butter.')
    expect(recreated?.textContent).toContain('1 1/2 cup Flour')
    // The rebuilt half never carries a verdict about what the user had.
    expect(recreated?.textContent).not.toContain('Missing')
    expect(recreated?.textContent).toContain("not recomputed against today's pantry")
  })

  it('asks for the serving count that was recorded', async () => {
    getScaledRecipe.mockResolvedValue(RECREATED)
    await open(INTERACTION)

    expect(getScaledRecipe.mock.calls[0]?.slice(0, 2)).toEqual(['53019', 2])
  })

  it('says so, in words, when the recipe is gone, and still shows the recorded half', async () => {
    getScaledRecipe.mockRejectedValue(
      new ApiError(404, { code: 'not_found', message: 'gone', trace_id: null }),
    )
    const host = await open(INTERACTION)

    expect(host.querySelector('[role="alert"]')?.textContent).toContain(
      'no longer in the recipe database',
    )
    expect(section(host, 'As recorded')?.textContent).toContain('Missing: sour cream')
  })

  it('shows a request with no recommendation as recorded only, with nothing rebuilt', async () => {
    const host = await open({
      ...INTERACTION,
      recommended_recipe_id: null,
      recommended_recipe_name: null,
      any_cookable: false,
      final_response: 'Nothing was cookable this run.',
    })

    expect(section(host, 'As recorded')?.textContent).toContain('Nothing was cookable')
    expect(section(host, 'Recreated')).toBeNull()
    expect(getScaledRecipe).not.toHaveBeenCalled()
  })
})
