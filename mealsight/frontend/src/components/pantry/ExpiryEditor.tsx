import { DURATION_UNITS, type ExpiryDraft, type ExpiryMode } from '@/lib/expiryDraft'

interface ExpiryEditorProps {
  draft: ExpiryDraft
  onChange: (draft: ExpiryDraft) => void
  disabled?: boolean
  /** Names the controls for assistive tech and tests: "Expiry source for <label>". */
  label: string
  /** For a new item: what the estimate would be, shown when the source is "Estimated". */
  estimateHint?: string
}

const FIELD =
  'rounded-sm border border-ink-900/10 bg-paper-raised px-3 py-2 text-body-lg text-ink-900'

/**
 * Where an item's expiry date comes from, and the inputs for it: an estimate (a guess from a table), the date
 * printed on the pack, or a manufacture date plus how long it lasts. The same control is used to edit a saved item
 * and to review a new one, so what "printed" and "estimated" mean never differs between the two.
 */
export function ExpiryEditor({
  draft,
  onChange,
  disabled = false,
  label,
  estimateHint,
}: ExpiryEditorProps) {
  const set = (patch: Partial<ExpiryDraft>): void => onChange({ ...draft, ...patch })
  return (
    <div className="flex flex-wrap items-end gap-3">
      <label className="flex min-w-0 max-w-full flex-col gap-1">
        <span className="text-label text-ink-600">Expiry</span>
        <select
          value={draft.mode}
          onChange={(event) => set({ mode: event.target.value as ExpiryMode })}
          disabled={disabled}
          className={`${FIELD} max-w-full`}
          aria-label={`Expiry source for ${label}`}
        >
          <option value="estimated">Estimated (a guess from a table)</option>
          <option value="printed">Date printed on the pack</option>
          <option value="derived">Made on a date, lasts a set time</option>
        </select>
      </label>
      {draft.mode === 'estimated' && estimateHint && (
        <p className="pb-2 font-mono text-label text-steel-400">{estimateHint}</p>
      )}
      {draft.mode === 'printed' && (
        <label className="flex flex-col gap-1">
          <span className="text-label text-ink-600">Expiry date</span>
          <input
            type="date"
            value={draft.printed}
            onChange={(event) => set({ printed: event.target.value })}
            disabled={disabled}
            className={`${FIELD} font-mono`}
            aria-label={`Expiry date for ${label}`}
          />
        </label>
      )}
      {draft.mode === 'derived' && (
        <>
          <label className="flex flex-col gap-1">
            <span className="text-label text-ink-600">Made on</span>
            <input
              type="date"
              value={draft.made}
              onChange={(event) => set({ made: event.target.value })}
              disabled={disabled}
              className={`${FIELD} font-mono`}
              aria-label={`Manufacture date for ${label}`}
            />
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-label text-ink-600">Lasts</span>
            <input
              type="number"
              min={1}
              step={1}
              value={draft.durationValue}
              onChange={(event) => set({ durationValue: event.target.value })}
              disabled={disabled}
              className={`${FIELD} w-20 font-mono`}
              aria-label={`Duration for ${label}`}
            />
          </label>
          <select
            value={draft.durationUnit}
            onChange={(event) => set({ durationUnit: event.target.value })}
            disabled={disabled}
            className={FIELD}
            aria-label={`Duration unit for ${label}`}
          >
            {DURATION_UNITS.map((unit) => (
              <option key={unit} value={unit}>
                {unit}
              </option>
            ))}
          </select>
        </>
      )}
    </div>
  )
}
