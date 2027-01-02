import { act } from 'react'
import { createRoot } from 'react-dom/client'
import type { Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '@/api/client'
import type { DeductedIngredient, SkippedIngredient } from '@/types/cook'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const editPantryItem = vi.fn()
vi.mock('@/api/pantry', () => ({
  editPantryItem: (...args: unknown[]) => editPantryItem(...args) as unknown,
}))

const { CookReceipt } = await import('@/components/recommend/result/CookReceipt')

const flour: SkippedIngredient = {
  name: 'Flour',
  reason: 'unit_mismatch',
  recipe_quantity: 0.25,
  recipe_unit: 'cup',
  pantry_quantity: 1,
  pantry_unit: 'bag',
  pantry_item_id: 55,
  pantry_name: 'all purpose flour',
  size_unit: 'g',
  size_units: ['g', 'ml'],
}

let root: Root | undefined
let container: HTMLElement | undefined
beforeEach(() => editPantryItem.mockReset())
afterEach(() => {
  if (root) act(() => root?.unmount())
  container?.remove()
  root = undefined
  container = undefined
})

function mount(skipped: SkippedIngredient[]): HTMLElement {
  container = document.createElement('div')
  document.body.appendChild(container)
  root = createRoot(container)
  act(() => root?.render(<CookReceipt deducted={[]} skipped={skipped} />))
  return container
}
function type(label: string, value: string): void {
  const input = container?.querySelector(`[aria-label="${label}"]`) as HTMLInputElement
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set
  act(() => {
    setter?.call(input, value)
    input.dispatchEvent(new Event('input', { bubbles: true }))
  })
}
const save = (): HTMLButtonElement =>
  [...(container?.querySelectorAll('button') ?? [])].find(
    (b) => b.textContent === 'Save size',
  ) as HTMLButtonElement

describe('a line that was not taken off because the row has no size', () => {
  it('says why in the receipt and offers the size field right there', () => {
    const el = mount([flour])
    expect(el.textContent).toContain('your pantry has 1 bag with no size, so nothing came off')
    expect(el.querySelector('[data-testid="set-size"]')).not.toBeNull()
    expect(el.querySelector('[role="dialog"]')).toBeNull() // inline, not a dialog
  })

  it('saves the size of one container on the row and says it is used from the next cook', async () => {
    editPantryItem.mockResolvedValueOnce({})
    const el = mount([flour])
    type('Amount for all purpose flour', '1000')
    await act(async () => save().click())
    expect(editPantryItem).toHaveBeenCalledWith(55, {
      package_amount: 1000,
      package_amount_unit: 'g',
    })
    expect(el.querySelector('[data-testid="size-saved"]')?.textContent).toContain(
      'each bag of all purpose flour holds 1000 g',
    )
  })

  it('refuses a blank size without calling the server, and shows the server’s reason when it refuses', async () => {
    const el = mount([flour])
    await act(async () => save().click())
    expect(editPantryItem).not.toHaveBeenCalled()
    expect(el.textContent).toContain('Enter how much is in each bag')
    editPantryItem.mockRejectedValueOnce(
      new ApiError(400, { code: 'invalid', message: 'No.', trace_id: 't' }),
    )
    type('Amount for all purpose flour', '5')
    await act(async () => save().click())
    expect(el.textContent).toContain('No.')
  })

  it('offers only the units that would convert', () => {
    const el = mount([{ ...flour, size_units: ['ml'], size_unit: 'ml' }])
    const units = [...el.querySelectorAll('select option')].map((o) => o.textContent)
    expect(units).toEqual(['ml', 'l'])
  })

  it('asks nothing of a line a size would not help', () => {
    const el = mount([{ ...flour, pantry_item_id: undefined }])
    expect(el.querySelector('[data-testid="set-size"]')).toBeNull()
    expect(el.textContent).toContain('counts it in bag')
  })
})

describe('the receipt: what asks for action is not the smallest text', () => {
  it('sets the notes that need the person at least as large and as dark as the lines that need nothing', () => {
    // Found 2027-01-02: the deduction lines were large and the "Not taken off your pantry" notes, which carry the
    // forms, were the smallest and palest text on the receipt.
    container = document.createElement('div')
    document.body.appendChild(container)
    root = createRoot(container)
    const deducted = [
      {
        name: 'Butter',
        before: 500,
        after: 475,
        quantity_removed: 25,
        quantity_requested: 25,
        short_by: 0,
        unit: 'g',
        before_text: '500 g',
        after_text: '475 g',
      },
    ] as unknown as DeductedIngredient[]
    const adjust: SkippedIngredient = {
      name: 'potato',
      reason: 'unit_mismatch',
      recipe_quantity: 2,
      recipe_unit: 'kg',
      pantry_quantity: 1,
      pantry_unit: 'bag',
    }
    act(() =>
      root?.render(
        <CookReceipt deducted={deducted} skipped={[adjust]} error="the pantry was busy" />,
      ),
    )
    const deductionLine = container.querySelector('[data-testid="cook-receipt"] li') as HTMLElement
    const note = container.querySelector('[data-testid="cook-receipt-notes"] li') as HTMLElement
    const error = container.querySelector('[data-testid="cook-receipt-error"]') as HTMLElement

    expect(deductionLine.className).toContain('text-body-lg')
    for (const el of [note, error]) {
      expect(el.className).toContain('text-body-lg')
      expect(el.className).toContain('text-ink-900')
      expect(el.className).not.toContain('text-label')
    }
    expect(note.textContent).toContain('Adjust it in the Pantry')
  })
})
