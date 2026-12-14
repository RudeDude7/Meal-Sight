import { fullnessColor } from '@/lib/packageAmount'

interface FillBarProps {
  /** 0 to 1. */
  value: number
  /** Read out by assistive tech, e.g. "322 g left of 450 g". */
  label: string
}

/**
 * How full something is: a recessed track (the same inset as Well) with a fill whose colour runs red, amber, green with how full it is.
 * Deliberately plain: no animation library, no chart library, nothing that is not already in the token set.
 */
export function FillBar({ value, label }: FillBarProps) {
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
        className="h-full rounded-pill transition-[width]"
        style={{ width: `${percent}%`, backgroundColor: fullnessColor(value) }}
      />
    </div>
  )
}
