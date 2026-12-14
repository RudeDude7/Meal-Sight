import { describe, expect, it } from 'vitest'

import {
  applyOutcomes,
  blankForm,
  describeConfirm,
  formsFromScan,
  toConfirmItem,
  validateForm,
  withName,
} from '@/lib/groceryCapture'
import type { ConfirmResult, GroceryScan, ProposedItem } from '@/types/pantry'

const proposed = (over: Partial<ProposedItem> = {}): ProposedItem => ({
  name: 'banana',
  quantity: 3,
  unit: 'count',
  category: 'fruit',
  freshness: null,
  confidence: 'high',
  estimated_shelf_days: 5,
  estimated_expiry_date: '2026-12-17',
  existing: null,
  ...over,
})

const scanOf = (...found: ProposedItem[]): GroceryScan => ({
  items: found,
  identified_count: found.length,
  crowded: found.length >= 8,
  as_of_date: '2026-12-12',
  timezone: 'UTC',
  scan_id: 's1',
  note: null,
  photo_quality: 'clear',
  vision_failed: false,
})

describe('forms from a scan', () => {
  it('pre-fills what vision found and leaves what it did not report blank', () => {
    const [banana, granola] = formsFromScan(
      scanOf(
        proposed(),
        proposed({ name: 'granola', quantity: null, unit: null, category: 'grain' }),
      ),
    )
    expect(banana).toMatchObject({
      name: 'banana',
      quantity: '3',
      unit: 'count',
      category: 'fruit',
    })
    expect(granola).toMatchObject({ name: 'granola', quantity: '', unit: '', category: 'grain' })
  })

  it('offers the shelf-life figure as an estimate, never as a date the user entered', () => {
    const [form] = formsFromScan(scanOf(proposed()))
    expect(form?.expiry.mode).toBe('estimated')
    expect(form?.estimateHint).toBe('Estimated ~5 days (Dec 17, 2026)')
    expect(toConfirmItem(form as NonNullable<typeof form>).expiry_date).toBeUndefined()
  })

  it('maps a category the form does not offer to "other" rather than losing the item', () => {
    const [form] = formsFromScan(scanOf(proposed({ category: 'mystery' })))
    expect(form?.category).toBe('other')
  })

  it('flags low-confidence items', () => {
    const [form] = formsFromScan(scanOf(proposed({ confidence: 'low' })))
    expect(form?.uncertain).toBe(true)
  })

  it('flags a hedged reading by its wording, whatever the confidence field says', () => {
    const [form] = formsFromScan(
      scanOf(proposed({ confidence: 'high', uncertain: true, vision_text: 'meat likely pork' })),
    )
    expect(form?.uncertain).toBe(true)
    expect(form?.visionText).toBe('meat likely pork')
  })

  it('shows a remembered correction as one, and sends vision’s own words back on confirm', () => {
    const [form] = formsFromScan(
      scanOf(
        proposed({
          name: 'ham',
          uncertain: true,
          vision_text: 'meat likely pork',
          corrected_from: 'meat likely pork',
        }),
      ),
    )
    expect(form?.correctedFrom).toBe('meat likely pork')
    const sent = toConfirmItem(form as NonNullable<typeof form>)
    expect(sent.vision_text).toBe('meat likely pork')
    expect(sent.name).toBe('ham')
  })

  it('gives every form its own key', () => {
    const forms = formsFromScan(scanOf(proposed(), proposed({ name: 'lime' })))
    expect(new Set([...forms.map((f) => f.key), blankForm().key]).size).toBe(3)
  })
})

describe('renaming a form', () => {
  const stocked = proposed({
    existing: { id: 1, quantity: 2, unit: 'count', added_date: '2026-12-10 12:00:00' },
  })

  it('drops "already in your pantry" when the name changes, because it described the old name', () => {
    const [form] = formsFromScan(scanOf(stocked))
    const renamed = withName(form as NonNullable<typeof form>, 'romaine lettuce')
    expect(renamed.existing).toBeNull()
    expect(renamed.mode).toBe('add')
  })

  it('restores it when the proposed name is typed back, however it is capitalised', () => {
    const [form] = formsFromScan(scanOf(stocked))
    const renamed = withName(form as NonNullable<typeof form>, 'lettuce')
    expect(withName(renamed, ' Banana ').existing).toEqual(stocked.existing)
  })
})

describe('a container amount on a form', () => {
  it('is not sent at all when left blank, so the item stays a plain count', () => {
    const sent = toConfirmItem({ ...blankForm(), name: 'kiwi', quantity: '3' })
    expect(sent).not.toHaveProperty('package_amount')
    expect(sent).not.toHaveProperty('package_amount_unit')
  })

  it('is sent with its unit, and a bad one is refused in words', () => {
    const form = { ...blankForm(), name: 'peanut butter', amount: { size: '450', unit: 'g' } }
    expect(toConfirmItem(form)).toMatchObject({ package_amount: 450, package_amount_unit: 'g' })
    expect(validateForm({ ...form, amount: { size: '-1', unit: 'g' } })).toMatch(/more than 0/)
  })
})

describe('validating and sending a form', () => {
  it('needs a name, and a quantity that is blank or above zero', () => {
    const base = blankForm()
    expect(validateForm(base)).toMatch(/name/)
    expect(validateForm({ ...base, name: 'kiwi' })).toBeNull()
    expect(validateForm({ ...base, name: 'kiwi', quantity: '0' })).toMatch(/more than 0/)
    expect(validateForm({ ...base, name: 'kiwi', quantity: '-2' })).toMatch(/more than 0/)
  })

  it('needs the date when the source is "printed"', () => {
    const form = {
      ...blankForm(),
      name: 'yogurt',
      expiry: { ...blankForm().expiry, mode: 'printed' as const },
    }
    expect(validateForm(form)).toMatch(/printed on the pack/)
  })

  it('sends a blank quantity and unit as null, not zero and not one', () => {
    const item = toConfirmItem({ ...blankForm(), name: ' Kiwi ', category: 'fruit' })
    expect(item).toMatchObject({ name: 'Kiwi', quantity: null, unit: null, mode: 'add' })
  })

  it('sends the add/replace choice only when the pantry already has the item', () => {
    const fresh = toConfirmItem({ ...blankForm(), name: 'kiwi', mode: 'replace' })
    expect(fresh.mode).toBe('add')
    const existing = toConfirmItem({
      ...blankForm(),
      name: 'kiwi',
      mode: 'replace',
      existing: { id: 1, quantity: 2, unit: 'count', added_date: '2026-12-01 00:00:00' },
    })
    expect(existing.mode).toBe('replace')
  })

  it('sends a printed date and a derived date in the shapes the server takes', () => {
    const printed = toConfirmItem({
      ...blankForm(),
      name: 'yogurt',
      expiry: { ...blankForm().expiry, mode: 'printed', printed: '2026-12-20' },
    })
    expect(printed.expiry_date).toBe('2026-12-20')
    const derived = toConfirmItem({
      ...blankForm(),
      name: 'tahini',
      expiry: {
        mode: 'derived',
        printed: '',
        made: '2026-11-01',
        durationValue: '6',
        durationUnit: 'months',
      },
    })
    expect(derived).toMatchObject({
      manufactured_date: '2026-11-01',
      duration_value: 6,
      duration_unit: 'months',
    })
  })
})

describe('after a confirmation', () => {
  const result = (statuses: ('added' | 'failed')[]): ConfirmResult => ({
    outcomes: statuses.map((status, i) => ({
      name: `item ${i}`,
      stored_name: status === 'failed' ? null : `item ${i}`,
      status,
      quantity_after: null,
      error: status === 'failed' ? 'unit conflict' : null,
    })),
    added_count: statuses.filter((s) => s === 'added').length,
    increased_count: 0,
    replaced_count: 0,
    failed_count: statuses.filter((s) => s === 'failed').length,
  })

  it('keeps only the forms that failed, each with its reason', () => {
    const forms = [blankForm(), blankForm(), blankForm()]
    const left = applyOutcomes(forms, result(['added', 'failed', 'added']).outcomes)
    expect(left).toHaveLength(1)
    expect(left[0]?.key).toBe(forms[1]?.key)
    expect(left[0]?.error).toBe('unit conflict')
  })

  it('says what was written and what still needs attention', () => {
    expect(describeConfirm(result(['added', 'added']))).toEqual({
      text: 'Added 2 items.',
      lines: [],
    })
    const partial = describeConfirm(result(['added', 'failed']))
    expect(partial.text).toBe('Added 1 item.')
    expect(partial.lines).toEqual(['item 1: unit conflict'])
  })

  it('names additions to existing stock and reset amounts separately', () => {
    const text = describeConfirm({
      outcomes: [],
      added_count: 1,
      increased_count: 2,
      replaced_count: 1,
      failed_count: 0,
    }).text
    expect(text).toBe('Added 1 item, added to 2 items you already had, reset the amount of 1 item.')
  })
})
