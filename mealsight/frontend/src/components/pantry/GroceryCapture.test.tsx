import { act } from 'react'
import { createRoot } from 'react-dom/client'
import type { Root } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '@/api/client'
import type { ConfirmResult, GroceryScan, ProposedItem } from '@/types/pantry'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const scanGroceries = vi.fn()
const confirmGroceries = vi.fn()
vi.mock('@/api/pantry', () => ({
  scanGroceries: (...args: unknown[]) => scanGroceries(...args) as unknown,
  confirmGroceries: (...args: unknown[]) => confirmGroceries(...args) as unknown,
}))
// The real photo input is a drop zone and a file picker; the flow only needs "a photo was chosen".
vi.mock('@/components/recommend/PhotoInput', () => ({
  PhotoInput: ({ onChange }: { onChange: (file: File | null) => void }) => (
    <button
      type="button"
      onClick={() => onChange(new File(['x'], 'shop.jpg', { type: 'image/jpeg' }))}
    >
      choose photo
    </button>
  ),
}))

const { GroceryCapture } = await import('@/components/pantry/GroceryCapture')

const found = (name: string, over: Partial<ProposedItem> = {}): ProposedItem => ({
  name,
  quantity: 2,
  unit: 'count',
  category: 'fruit',
  freshness: null,
  confidence: 'high',
  estimated_shelf_days: 7,
  estimated_expiry_date: '2026-12-19',
  existing: null,
  ...over,
})

const scanOf = (items: ProposedItem[], over: Partial<GroceryScan> = {}): GroceryScan => ({
  items,
  identified_count: items.length,
  crowded: items.length >= 8,
  as_of_date: '2026-12-12',
  timezone: 'UTC',
  scan_id: 'ticket-1',
  note: null,
  photo_quality: 'clear',
  vision_failed: false,
  ...over,
})

let root: Root | undefined
let container: HTMLElement | undefined
const onConfirmed = vi.fn()

beforeEach(() => {
  sessionStorage.clear()
  scanGroceries.mockReset()
  confirmGroceries.mockReset()
  onConfirmed.mockReset()
})
afterEach(() => {
  if (root) act(() => root?.unmount())
  container?.remove()
  root = undefined
  container = undefined
})

function mount(): HTMLElement {
  container = document.createElement('div')
  document.body.appendChild(container)
  root = createRoot(container)
  act(() =>
    root?.render(
      <MemoryRouter>
        <GroceryCapture onConfirmed={onConfirmed} />
      </MemoryRouter>,
    ),
  )
  return container
}
const text = (): string => container?.textContent ?? ''
function button(label: string | RegExp): HTMLButtonElement {
  const found = [...(container?.querySelectorAll('button') ?? [])].find((b) =>
    typeof label === 'string' ? b.textContent?.trim() === label : label.test(b.textContent ?? ''),
  )
  if (!found) throw new Error(`no "${String(label)}" button in: ${text()}`)
  return found as HTMLButtonElement
}
function type(label: string, value: string): void {
  const input = container?.querySelector(`[aria-label="${label}"]`) as
    HTMLInputElement | HTMLSelectElement
  const proto =
    input instanceof HTMLSelectElement ? HTMLSelectElement.prototype : HTMLInputElement.prototype
  const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set
  act(() => {
    setter?.call(input, value)
    input.dispatchEvent(
      new Event(input instanceof HTMLSelectElement ? 'change' : 'input', { bubbles: true }),
    )
  })
}
async function readPhoto(scan: GroceryScan): Promise<void> {
  scanGroceries.mockResolvedValueOnce(scan)
  act(() => button('Photograph groceries').click())
  act(() => button('choose photo').click())
  await act(async () => button('Read photo').click())
}

describe('the grocery capture flow', () => {
  it('writes nothing until confirmed, and says to photograph items one at a time', () => {
    mount()
    expect(text()).toContain('Nothing is saved until you do')
    act(() => button('Photograph groceries').click())
    expect(text()).toContain('photograph items one at a time')
    expect(confirmGroceries).not.toHaveBeenCalled()
  })

  it('shows one editable form per proposed item, pre-filled', async () => {
    mount()
    await readPhoto(scanOf([found('banana'), found('lime', { quantity: null, unit: null })]))
    expect(container?.querySelectorAll('[aria-label^="Name for"]')).toHaveLength(2)
    expect(
      (container?.querySelector('[aria-label="Quantity for banana"]') as HTMLInputElement).value,
    ).toBe('2')
    expect(
      (container?.querySelector('[aria-label="Quantity for lime"]') as HTMLInputElement).value,
    ).toBe('')
    expect(text()).toContain('Estimated ~7 days')
    expect(confirmGroceries).not.toHaveBeenCalled()
  })

  it('confirms the corrected list: an edit, a removal and an item vision missed', async () => {
    mount()
    await readPhoto(scanOf([found('banan'), found('kiwi'), found('rock')]))
    type('Name for banan', 'banana')
    type('Quantity for banana', '6')
    const removeRock = container?.querySelector('[aria-label="Remove rock"]') as HTMLButtonElement
    act(() => removeRock.click())
    act(() => button('Add an item vision missed').click())
    type('Name for new item', 'oats')
    type('Category for oats', 'grain')

    confirmGroceries.mockResolvedValueOnce({
      outcomes: [],
      added_count: 0,
      increased_count: 0,
      replaced_count: 0,
      failed_count: 0,
    } satisfies ConfirmResult)
    await act(async () => button(/^Add \d+ items? to pantry$/).click())

    expect(confirmGroceries).toHaveBeenCalledTimes(1)
    const [ticket, sent] = confirmGroceries.mock.calls[0] as [
      string,
      { name: string; quantity: number | null }[],
    ]
    expect(ticket).toBe('ticket-1')
    expect(sent.map((s) => s.name)).toContain('banana')
    expect(sent.map((s) => s.name)).toContain('oats')
    expect(sent.map((s) => s.name)).not.toContain('rock')
  })

  it('a photo where vision finds nothing says so and offers a way forward', async () => {
    mount()
    await readPhoto(scanOf([], { note: 'No food visible.' }))
    expect(container?.querySelector('[data-testid="capture-message"]')?.textContent).toContain(
      'No items found in that photo',
    )
    expect(container?.querySelectorAll('[aria-label^="Name for"]')).toHaveLength(0)
    act(() => button('Add an item vision missed').click())
    expect(container?.querySelectorAll('[aria-label^="Name for"]')).toHaveLength(1)
  })

  it('tells "the model could not be reached" apart from "found nothing"', async () => {
    mount()
    await readPhoto(scanOf([], { vision_failed: true }))
    expect(container?.querySelector('[data-testid="capture-message"]')?.textContent).toContain(
      'photo reader isn’t available',
    )
  })

  it('shows every one of twenty proposed items, with a note that a crowded photo is less accurate', async () => {
    mount()
    await readPhoto(scanOf(Array.from({ length: 20 }, (_v, i) => found(`item ${i}`))))
    expect(container?.querySelectorAll('[aria-label^="Name for"]')).toHaveLength(20)
    expect(container?.querySelector('[data-testid="crowded-note"]')?.textContent).toContain(
      'A lot for one photo',
    )
    expect(text()).toContain('Vision found 20 items')
    expect(
      [...(container?.querySelectorAll('button') ?? [])].filter((b) =>
        /^Add 20 items/.test(b.textContent ?? ''),
      ),
    ).toHaveLength(2)
  })

  it('shows what is already in the pantry, with the arithmetic, and lets the user replace instead', async () => {
    mount()
    await readPhoto(
      scanOf([
        found('banana', {
          existing: { id: 1, quantity: 2, unit: 'count', added_date: '2026-12-10 12:00:00' },
        }),
      ]),
    )
    expect(container?.querySelector('[data-testid="existing-line"]')?.textContent).toBe(
      'Already in your pantry: 2 count. Adding 2 makes 4.',
    )
    type('Add or replace for banana', 'replace')
    expect(container?.querySelector('[data-testid="existing-line"]')?.textContent).toContain(
      'It will be set to 2',
    )
  })

  it('stops claiming stock the pantry holds once the item is renamed', async () => {
    mount()
    await readPhoto(
      scanOf([
        found('salad greens', {
          existing: { id: 1, quantity: 1, unit: 'container', added_date: '2026-12-10 12:00:00' },
        }),
      ]),
    )
    expect(container?.querySelector('[data-testid="existing-line"]')).not.toBeNull()
    type('Name for salad greens', 'romaine lettuce')
    expect(container?.querySelector('[data-testid="existing-line"]')).toBeNull()
  })

  it('refuses to confirm a form that is not valid, and says which', async () => {
    mount()
    await readPhoto(scanOf([found('banana')]))
    type('Name for banana', '')
    await act(async () => button(/^Add 1 item to pantry$/).click())
    expect(confirmGroceries).not.toHaveBeenCalled()
    expect(text()).toContain('Give this item a name')
  })

  it('keeps the items that failed, with the reason, and retries them on the fresh ticket', async () => {
    mount()
    await readPhoto(scanOf([found('flour'), found('kiwi')]))
    confirmGroceries.mockResolvedValueOnce({
      outcomes: [
        {
          name: 'flour',
          stored_name: null,
          status: 'failed',
          quantity_after: null,
          error: 'Change the unit.',
        },
        { name: 'kiwi', stored_name: 'kiwi', status: 'added', quantity_after: 2, error: null },
      ],
      added_count: 1,
      increased_count: 0,
      replaced_count: 0,
      failed_count: 1,
      next_scan_id: 'ticket-2',
    } satisfies ConfirmResult)
    await act(async () => button(/^Add 2 items to pantry$/).click())
    expect(onConfirmed).toHaveBeenCalledWith(expect.objectContaining({ tone: 'negative' }))
    expect(container?.querySelectorAll('[aria-label^="Name for"]')).toHaveLength(1)
    expect(text()).toContain('Change the unit.')

    confirmGroceries.mockResolvedValueOnce({
      outcomes: [],
      added_count: 0,
      increased_count: 0,
      replaced_count: 0,
      failed_count: 0,
    })
    await act(async () => button(/^Add 1 item to pantry$/).click())
    expect(confirmGroceries.mock.calls[1]?.[0]).toBe('ticket-2')
  })

  it('shows the server’s reason when a scan was already used', async () => {
    mount()
    await readPhoto(scanOf([found('banana')]))
    confirmGroceries.mockRejectedValueOnce(
      new ApiError(409, {
        code: 'scan_already_used',
        message: 'These groceries were already added.',
        trace_id: null,
      }),
    )
    await act(async () => button(/^Add 1 item to pantry$/).click())
    expect(text()).toContain('These groceries were already added.')
    expect(container?.querySelectorAll('[aria-label^="Name for"]')).toHaveLength(1)
  })
})
