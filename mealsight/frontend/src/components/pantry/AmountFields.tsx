import { AMOUNT_UNITS, unitsOfKind, type AmountDraft } from '@/lib/packageAmount'

interface AmountFieldsProps {
  draft: AmountDraft
  onChange: (draft: AmountDraft) => void
  disabled?: boolean
  /** Names the fields for assistive tech and tests: "Amount for flour". */
  label: string
  /** Shown above the size field. */
  heading?: string
  /** Offer only mass units ("g") and/or volume units ("ml"); all of them when omitted. */
  kinds?: ('g' | 'ml')[]
}

const FIELD =
  'rounded-sm border border-ink-900/10 bg-paper-raised px-3 py-2 text-body-lg text-ink-900'

/**
 * The size of ONE container, from the label ("450" "g"). Optional: leave it blank and the item is a plain count,
 * exactly as before. With it, cooking draws from the amount and the pantry shows how full the container is.
 */
export function AmountFields({
  draft,
  onChange,
  disabled,
  label,
  heading = 'Amount in each (optional)',
  kinds,
}: AmountFieldsProps) {
  return (
    <div className="flex items-end gap-2">
      <label className="flex flex-col gap-1">
        <span className="text-label text-ink-600">{heading}</span>
        <input
          type="number"
          min={0}
          step="any"
          value={draft.size}
          onChange={(event) => onChange({ ...draft, size: event.target.value })}
          disabled={disabled}
          placeholder="e.g. 450"
          className={`w-28 font-mono ${FIELD}`}
          aria-label={`Amount for ${label}`}
        />
      </label>
      <select
        value={draft.unit}
        onChange={(event) => onChange({ ...draft, unit: event.target.value })}
        disabled={disabled}
        className={FIELD}
        aria-label={`Amount unit for ${label}`}
      >
        {(kinds ? unitsOfKind(kinds) : AMOUNT_UNITS).map((unit) => (
          <option key={unit} value={unit}>
            {unit}
          </option>
        ))}
      </select>
    </div>
  )
}
