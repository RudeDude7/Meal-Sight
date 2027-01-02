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
const matchGroceryLines = vi.fn()
const markGroceryBought = vi.fn()
vi.mock('@/api/grocery', () => ({
  matchGroceryLines: (...args: unknown[]) => matchGroceryLines(...args) as unknown,
  markGroceryBought: (...args: unknown[]) => markGroceryBought(...args) as unknown,
}))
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
  matchGroceryLines.mockReset()
  markGroceryBought.mockReset()
  onConfirmed.mockReset()
})
afterEach(() => {
  if (root) act(() => root?.unmount())
  container?.remove()
  root = undefined
  container = undefined
})

function mount(groceryListId?: number): HTMLElement {
  container = document.createElement('div')
  document.body.appendChild(container)
  root = createRoot(container)
  act(() =>
    root?.render(
      <MemoryRouter>
        <GroceryCapture onConfirmed={onConfirmed} groceryListId={groceryListId} />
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
  it('says where the photo goes before the photo is chosen', () => {
    const page = mount()
    act(() => button('Photograph groceries').click())
    const note = page.querySelector('[data-testid="upload-privacy-note"]') as HTMLElement
    expect(note.textContent).toContain('photos go to Mistral')
    expect(note.textContent).not.toContain('Groq')
    const fileInput = button('choose photo')
    expect(note.compareDocumentPosition(fileInput) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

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

  it('asks for the amount in each bag, with what happens without it, and starts a bottle in ml', async () => {
    mount()
    await readPhoto(
      scanOf([
        found('flour', { quantity: 1, unit: 'bag' }),
        found('olive oil', { quantity: 1, unit: 'bottle' }),
        found('apple', { quantity: 3, unit: 'count' }),
      ]),
    )
    expect(text()).toContain('Amount in each bag')
    expect(text()).toContain('Amount in each bottle')
    expect(text()).toContain('cooking can’t take anything off it')
    expect(
      (container?.querySelector('[aria-label="Amount unit for flour"]') as HTMLSelectElement).value,
    ).toBe('g')
    expect(
      (container?.querySelector('[aria-label="Amount unit for olive oil"]') as HTMLSelectElement)
        .value,
    ).toBe('ml')
    expect(container?.querySelectorAll('[data-testid="size-nudge"]')).toHaveLength(2) // not the apple
    type('Amount for flour', '1000')
    expect(container?.querySelectorAll('[data-testid="size-nudge"]')).toHaveLength(1)
  })

  it('sends the size typed for a bag, and starts from the size the pantry already holds', async () => {
    mount()
    await readPhoto(
      scanOf([
        found('flour', { quantity: 2, unit: 'bag' }),
        found('tomato', {
          quantity: 1,
          unit: 'tin',
          existing: {
            id: 1,
            quantity: 2,
            unit: 'tin',
            added_date: '2026-12-01',
            package_amount: 400,
            package_unit: 'g',
          },
        }),
      ]),
    )
    expect(
      (container?.querySelector('[aria-label="Amount for tomato"]') as HTMLInputElement).value,
    ).toBe('400')
    type('Amount for flour', '1.5')
    type('Amount unit for flour', 'kg')
    confirmGroceries.mockResolvedValueOnce({ outcomes: [], replaced_count: 0 })
    await act(async () => button(/Add 2 items/).click())
    const sent = (confirmGroceries.mock.calls[0] as [string, Record<string, unknown>[]])[1]
    expect(sent[0]).toMatchObject({
      name: 'flour',
      quantity: 2,
      package_amount: 1.5,
      package_amount_unit: 'kg',
    })
    expect(sent[1]).toMatchObject({ name: 'tomato', package_amount: 400, package_amount_unit: 'g' })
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

describe('photographing groceries from the Grocery page', () => {
  const settled = (): ConfirmResult => ({
    outcomes: [
      { name: 'tomato', stored_name: 'tomato', status: 'added', quantity_after: 2, error: null },
      { name: 'oats', stored_name: 'oats', status: 'added', quantity_after: 1, error: null },
    ],
    added_count: 2,
    increased_count: 0,
    replaced_count: 0,
    failed_count: 0,
  })
  const flush = async (): Promise<void> => {
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 400))
    })
  }
  const matched = (): void => {
    matchGroceryLines.mockResolvedValue([
      { name: 'tomato', line: 'tomato', quantity_text: '2 tomatoes' },
      { name: 'oats', line: null, quantity_text: null },
    ])
  }

  it('offers the lines an item matches and ticks none of them', async () => {
    matched()
    mount(9)
    await readPhoto(scanOf([found('tomato'), found('oats')]))
    await flush()

    const block = container?.querySelector('[data-testid="mark-bought"]')
    expect(block?.textContent).toContain('One item is also on your shopping list')
    expect(block?.textContent).toContain('Mark tomato bought (the list has 2 tomatoes)')
    expect(block?.textContent).not.toContain('oats') // not on the list: nothing to ask
    const box = container?.querySelector(
      'input[aria-label="Mark tomato bought"]',
    ) as HTMLInputElement
    expect(box.checked).toBe(false)
    expect(matchGroceryLines).toHaveBeenCalledWith(9, ['tomato', 'oats'])
  })

  it('declining leaves the list untouched, and every item still goes to the pantry', async () => {
    matched()
    confirmGroceries.mockResolvedValueOnce(settled())
    mount(9)
    await readPhoto(scanOf([found('tomato'), found('oats')]))
    await flush()
    await act(async () => button(/^Add \d+ items? to pantry$/).click())

    expect(confirmGroceries).toHaveBeenCalledTimes(1)
    expect(markGroceryBought).not.toHaveBeenCalled()
    const summary = onConfirmed.mock.calls[0]?.[0] as { lines: string[] }
    expect(summary.lines).toContain('Your shopping list was left as it was.')
  })

  it('marks a line bought only when it is ticked, and only the ticked one', async () => {
    matched()
    confirmGroceries.mockResolvedValueOnce(settled())
    markGroceryBought.mockResolvedValueOnce({ list: {}, bought: ['tomato'], not_on_list: [] })
    mount(9)
    await readPhoto(scanOf([found('tomato'), found('oats')]))
    await flush()
    await act(async () =>
      (container?.querySelector('input[aria-label="Mark tomato bought"]') as HTMLElement).click(),
    )
    await act(async () => button(/^Add \d+ items? to pantry$/).click())

    expect(markGroceryBought).toHaveBeenCalledWith(9, ['tomato'])
    const summary = onConfirmed.mock.calls[0]?.[0] as { lines: string[] }
    expect(summary.lines.join(' ')).toContain('Marked bought on your shopping list: tomato.')
  })

  it('an item that is not on the list goes to the pantry and asks nothing', async () => {
    matchGroceryLines.mockResolvedValue([{ name: 'oats', line: null, quantity_text: null }])
    confirmGroceries.mockResolvedValueOnce({ ...settled(), outcomes: [settled().outcomes[1]!] })
    mount(9)
    await readPhoto(scanOf([found('oats')]))
    await flush()

    expect(container?.querySelector('[data-testid="mark-bought"]')).toBeNull()
    await act(async () => button(/^Add \d+ items? to pantry$/).click())
    expect(markGroceryBought).not.toHaveBeenCalled()
    expect(confirmGroceries).toHaveBeenCalledTimes(1)
  })

  it('asks nothing of the list on the Pantry page (no list in play)', async () => {
    mount()
    await readPhoto(scanOf([found('tomato')]))
    await flush()
    expect(matchGroceryLines).not.toHaveBeenCalled()
    expect(container?.querySelector('[data-testid="mark-bought"]')).toBeNull()
  })
})
