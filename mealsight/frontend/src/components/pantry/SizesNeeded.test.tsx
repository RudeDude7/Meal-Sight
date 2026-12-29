import { act } from 'react'
import { createRoot } from 'react-dom/client'
import type { Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '@/api/client'
import type { SizeNeed } from '@/types/pantry'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const getSizesNeeded = vi.fn()
const editPantryItem = vi.fn()
vi.mock('@/api/pantry', () => ({
  getSizesNeeded: (...args: unknown[]) => getSizesNeeded(...args) as unknown,
  editPantryItem: (...args: unknown[]) => editPantryItem(...args) as unknown,
}))

const { SizesNeeded } = await import('@/components/pantry/SizesNeeded')

const need = (id: number, name: string, n: number, over: Partial<SizeNeed> = {}): SizeNeed => ({
  id,
  name,
  quantity: 1,
  unit: 'bag',
  recipes_affected: n,
  size_unit: 'g',
  size_units: ['g', 'ml'],
  ...over,
})
const BUTTER = need(1, 'butter', 83, { unit: 'container' })
const OIL = need(2, 'olive oil', 70, { unit: 'bottle', size_unit: 'ml' })
const SUGAR = need(3, 'sugar', 1)

let root: Root | undefined
let container: HTMLElement | undefined
const onSaved = vi.fn()

beforeEach(() => {
  getSizesNeeded.mockReset()
  editPantryItem.mockReset()
  onSaved.mockReset()
})
afterEach(() => {
  if (root) act(() => root?.unmount())
  container?.remove()
  root = undefined
  container = undefined
})

async function mount(items: SizeNeed[]): Promise<HTMLElement> {
  getSizesNeeded.mockResolvedValue({ items, count: items.length })
  container = document.createElement('div')
  document.body.appendChild(container)
  root = createRoot(container)
  await act(async () => root?.render(<SizesNeeded onSaved={onSaved} />))
  return container
}
const text = (): string => container?.textContent ?? ''
const button = (label: string | RegExp): HTMLButtonElement =>
  [...(container?.querySelectorAll('button') ?? [])].find((b) =>
    typeof label === 'string' ? b.textContent?.trim() === label : label.test(b.textContent ?? ''),
  ) as HTMLButtonElement
function type(label: string, value: string): void {
  const input = container?.querySelector(`[aria-label="${label}"]`) as HTMLInputElement
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set
  act(() => {
    setter?.call(input, value)
    input.dispatchEvent(new Event('input', { bubbles: true }))
  })
}
const submit = async (label: string): Promise<void> => {
  const form = (container?.querySelector(`[aria-label="${label}"]`) as HTMLElement).closest('form')
  await act(async () => form?.requestSubmit())
}

describe('the sizes-needed strip and list', () => {
  it('says how many rows need a size, and shows nothing when none do', async () => {
    await mount([BUTTER, OIL, SUGAR])
    expect(container?.querySelector('[data-testid="sizes-needed-strip"]')?.textContent).toBe(
      '3 items need a size before cooking can use them.',
    )
    expect(container?.querySelector('[data-testid="sizes-list"]')).toBeNull()
    act(() => root?.unmount())
    container?.remove()
    await mount([])
    expect(text()).toBe('')
  })

  it('opens inline, in the order given, with how many recipes each row affects', async () => {
    await mount([BUTTER, OIL, SUGAR])
    act(() => button('Set sizes').click())
    expect(container?.querySelector('[role="dialog"]')).toBeNull()
    const rows = [...(container?.querySelectorAll('[data-testid="size-row"] p') ?? [])].map(
      (p) => p.textContent,
    )
    expect(rows).toEqual([
      'butter · 1 container · used by 83 recipes',
      'olive oil · 1 bottle · used by 70 recipes',
      'sugar · 1 bag · used by 1 recipe',
    ])
  })

  it('starts every size blank, and a bottle in ml', async () => {
    await mount([BUTTER, OIL])
    act(() => button('Set sizes').click())
    const sizes = [
      ...(container?.querySelectorAll('input[type="number"]') ?? []),
    ] as HTMLInputElement[]
    expect(sizes.map((i) => i.value)).toEqual(['', ''])
    const units = [...(container?.querySelectorAll('select') ?? [])] as HTMLSelectElement[]
    expect(units.map((s) => s.value)).toEqual(['g', 'ml'])
  })

  it('saves the typed size on the row, reloads the list and tells the page', async () => {
    editPantryItem.mockResolvedValueOnce({})
    await mount([BUTTER, OIL])
    act(() => button('Set sizes').click())
    type('Amount for butter', '250')
    getSizesNeeded.mockResolvedValue({ items: [OIL], count: 1 })
    await submit('Amount for butter')
    expect(editPantryItem).toHaveBeenCalledWith(1, {
      package_amount: 250,
      package_amount_unit: 'g',
    })
    expect(onSaved).toHaveBeenCalled()
    expect(container?.querySelector('[data-testid="sizes-needed-strip"]')?.textContent).toContain(
      '1 item needs',
    )
    expect(text()).not.toContain('butter ·')
  })

  it('refuses a blank size without calling the server', async () => {
    await mount([BUTTER])
    act(() => button('Set sizes').click())
    await submit('Amount for butter')
    expect(editPantryItem).not.toHaveBeenCalled()
    expect(text()).toContain('Enter how much is in each one, or Skip.')
  })

  it('says so in words, and reads the list again, when the row was deleted while the list was open', async () => {
    editPantryItem.mockRejectedValueOnce(
      new ApiError(404, {
        code: 'not_found',
        message: "No pantry_item found with id '1'.",
        trace_id: 't',
      }),
    )
    await mount([BUTTER, OIL])
    act(() => button('Set sizes').click())
    type('Amount for butter', '250')
    getSizesNeeded.mockResolvedValue({ items: [OIL], count: 1 })
    await submit('Amount for butter')
    expect(getSizesNeeded).toHaveBeenCalledTimes(2)
    expect(text()).not.toContain('No pantry_item found')
    expect(text()).not.toContain('butter · 1 container')
    expect(text()).toContain('olive oil')
  })

  it('Skip hides a row for now, keeps counting it, and can show it again', async () => {
    await mount([BUTTER, OIL])
    act(() => button('Set sizes').click())
    const skip = container?.querySelector('[data-testid="size-row"]')?.querySelectorAll('button')[1]
    act(() => skip?.click())
    expect(text()).not.toContain('butter · 1 container')
    expect(text()).toContain('olive oil · 1 bottle')
    expect(container?.querySelector('[data-testid="sizes-needed-strip"]')?.textContent).toContain(
      '2 items need',
    )
    act(() => button(/Show 1 skipped/).click())
    expect(text()).toContain('butter · 1 container')
  })

  it('does not remember a skip: a fresh mount lists the row again', async () => {
    await mount([BUTTER])
    act(() => button('Set sizes').click())
    act(() =>
      container?.querySelector('[data-testid="size-row"]')?.querySelectorAll('button')[1]?.click(),
    )
    act(() => root?.unmount())
    container?.remove()
    await mount([BUTTER])
    act(() => button('Set sizes').click())
    expect(text()).toContain('butter · 1 container')
  })
})
