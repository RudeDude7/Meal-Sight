import { amountText } from '@/lib/plurals'
import { AmountFields } from '@/components/pantry/AmountFields'
import { ExpiryEditor } from '@/components/pantry/ExpiryEditor'
import { Button } from '@/components/primitives/Button'
import { Stamp } from '@/components/primitives/Stamp'
import { Ticket } from '@/components/primitives/Ticket'
import { Well } from '@/components/primitives/Well'
import type { CaptureForm } from '@/lib/groceryCapture'
import { isContainerUnit } from '@/lib/packageAmount'
import { PANTRY_CATEGORIES } from '@/lib/pantryCategories'

interface CaptureItemFormProps {
  form: CaptureForm
  onChange: (patch: Partial<CaptureForm>) => void
  onRemove: () => void
  disabled?: boolean
}

const FIELD =
  'rounded-sm border border-ink-900/10 bg-paper-raised px-3 py-2 text-body-lg text-ink-900'

/** What confirming will do to an item the pantry already holds, with the arithmetic shown. */
function existingLine(form: CaptureForm): string | null {
  const existing = form.existing
  if (existing === null) return null
  const have =
    existing.quantity === null ? 'an unknown amount' : amountText(existing.quantity, existing.unit)
  const added = Number(form.quantity)
  if (form.quantity.trim() === '' || Number.isNaN(added) || added <= 0) {
    return `Already in your pantry: ${have}.`
  }
  if (form.mode === 'replace') return `Already in your pantry: ${have}. It will be set to ${added}.`
  if (existing.quantity === null) return `Already in your pantry: ${have}.`
  return `Already in your pantry: ${have}. Adding ${added} makes ${existing.quantity + added}.`
}

/**
 * One proposed item as an editable form: every field the pantry stores (name, quantity, unit, category and the
 * expiry), pre-filled with what vision found and left blank where it found nothing. A Well inside a Ticket, like
 * every other input surface. "Not this" removes an item vision got wrong.
 */
export function CaptureItemForm({
  form,
  onChange,
  onRemove,
  disabled = false,
}: CaptureItemFormProps) {
  const label = form.name.trim() || 'new item'
  const line = existingLine(form)
  return (
    <Ticket padding="compact">
      <Well className="flex flex-col gap-3 p-4">
        <div className="flex flex-wrap items-end gap-3">
          <label className="flex flex-col gap-1">
            <span className="text-label text-ink-600">Item</span>
            <input
              type="text"
              value={form.name}
              onChange={(event) => onChange({ name: event.target.value })}
              disabled={disabled}
              className={`${FIELD} w-56`}
              aria-label={`Name for ${label}`}
            />
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-label text-ink-600">Quantity</span>
            <input
              type="number"
              min={0}
              step="any"
              value={form.quantity}
              onChange={(event) => onChange({ quantity: event.target.value })}
              placeholder="unknown"
              disabled={disabled}
              className={`${FIELD} w-24 font-mono`}
              aria-label={`Quantity for ${label}`}
            />
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-label text-ink-600">Unit</span>
            <input
              type="text"
              value={form.unit}
              onChange={(event) => onChange({ unit: event.target.value })}
              placeholder="optional"
              disabled={disabled}
              className={`${FIELD} w-24`}
              aria-label={`Unit for ${label}`}
            />
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-label text-ink-600">Category</span>
            <select
              value={form.category}
              onChange={(event) => onChange({ category: event.target.value })}
              disabled={disabled}
              className={FIELD}
              aria-label={`Category for ${label}`}
            >
              {PANTRY_CATEGORIES.map((cat) => (
                <option key={cat} value={cat}>
                  {cat}
                </option>
              ))}
            </select>
          </label>
          <Button
            variant="ghost"
            onClick={onRemove}
            disabled={disabled}
            aria-label={`Remove ${label}`}
          >
            Not this
          </Button>
          {form.uncertain && <Stamp signal="info">vision wasn’t sure</Stamp>}
        </div>

        {form.correctedFrom !== null && (
          <p className="text-label text-ink-700" data-testid="corrected-line">
            Corrected from “{form.correctedFrom}”, because you renamed it before. Change the name to
            undo.
          </p>
        )}
        {form.correctedFrom === null && form.uncertain && form.visionText !== null && (
          <p className="text-label text-ink-700" data-testid="vision-wrote-line">
            Vision wrote “{form.visionText}”. If you rename it, the next photo will remember.
          </p>
        )}

        <AmountFields
          draft={form.amount}
          onChange={(amount) => onChange({ amount })}
          disabled={disabled}
          label={label}
          heading={
            isContainerUnit(form.unit)
              ? `Amount in each ${form.unit.trim().toLowerCase().replace(/s$/, '')}`
              : undefined
          }
        />
        {isContainerUnit(form.unit) && form.amount.size.trim() === '' && (
          <p className="text-label text-ink-700" data-testid="size-nudge">
            Without the amount in each {form.unit.trim().toLowerCase().replace(/s$/, '')}, cooking
            can’t take anything off it. It’s on the label, and you can add it later.
          </p>
        )}

        <ExpiryEditor
          draft={form.expiry}
          onChange={(expiry) => onChange({ expiry })}
          disabled={disabled}
          label={label}
          estimateHint={form.estimateHint ?? undefined}
        />

        {line !== null && (
          <div className="flex flex-wrap items-center gap-3">
            <p className="text-label text-ink-900" data-testid="existing-line">
              {line}
            </p>
            <select
              value={form.mode}
              onChange={(event) => onChange({ mode: event.target.value as 'add' | 'replace' })}
              disabled={disabled}
              className={FIELD}
              aria-label={`Add or replace for ${label}`}
            >
              <option value="add">Add to what I have</option>
              <option value="replace">Replace what I have</option>
            </select>
          </div>
        )}

        {form.error && <p className="text-label text-signal-negative">{form.error}</p>}
      </Well>
    </Ticket>
  )
}
