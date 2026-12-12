import { useEffect, useState } from 'react'

/** Re-read the clock this often. Expiry moves in whole days, so a ticking seconds hand would only be motion. */
const REFRESH_MS = 15_000

function formatNow(now: Date): { date: string; time: string; zone: string } {
  return {
    date: now.toLocaleDateString('en-US', {
      weekday: 'short',
      day: 'numeric',
      month: 'short',
      year: 'numeric',
    }),
    time: now.toLocaleTimeString('en-US', { hour12: false, hour: '2-digit', minute: '2-digit' }),
    zone:
      new Intl.DateTimeFormat('en-US', { timeZoneName: 'short' })
        .formatToParts(now)
        .find((part) => part.type === 'timeZoneName')?.value ?? '',
  }
}

/**
 * The current date and time, for the Pantry page. Every "N days left" on this page is the item's estimated
 * shelf life minus the days since it was added, computed against the real clock, so showing the clock is what
 * makes those figures legible instead of mysterious. Set in IBM Plex Mono like every other data readout.
 * (The server counts days in UTC; this shows the browser's own clock, zone included.)
 */
export function CurrentDateTime() {
  const [now, setNow] = useState(() => new Date())

  useEffect(() => {
    const interval = setInterval(() => setNow(new Date()), REFRESH_MS)
    return () => clearInterval(interval)
  }, [])

  const { date, time, zone } = formatNow(now)
  return (
    <p className="font-mono text-label tabular-nums text-steel-400" data-testid="current-datetime">
      <time dateTime={now.toISOString()}>
        {date} · {time} {zone}
      </time>
    </p>
  )
}
