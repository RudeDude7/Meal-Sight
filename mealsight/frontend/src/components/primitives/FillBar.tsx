import type { FullnessTone } from '@/lib/packageAmount'

interface FillBarProps {
  /** 0 to 1. */
  value: number
  tone: FullnessTone
  /** Read out by assistive tech, e.g. "322 g left of 450 g". */
  label: string
}

const TONE_CLASS: Record<FullnessTone, string> = {
  positive: 'bg-signal-positive',
  active: 'bg-signal-active',
  negative: 'bg-signal-negative',
}

/**
 * How full something is: a recessed track (the same inset as Well) with a fill in one of the signal colours.
 * Deliberately plain: no animation library, no chart library, nothing that is not already in the token set.
 */
export function FillBar({ value, tone, label }: FillBarProps) {
  const percent = Math.round(Math.max(0, Math.min(1, value)) * 100)
  return (
    <div
      role="meter"
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={percent}
      aria-label={label}
      className="h-2 w-full overflow-hidden rounded-pill bg-paper-1 shadow-well"
    >
      <div
        className={['h-full rounded-pill transition-[width]', TONE_CLASS[tone]].join(' ')}
        style={{ width: `${percent}%` }}
      />
    </div>
  )
}
