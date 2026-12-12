/**
 * The viewer's IANA timezone ("America/New_York"), or "UTC" when the browser will not say.
 *
 * It is sent with every request that counts days to expiry. The server counts in calendar days in the zone it is
 * given, so the "N days left" on screen and the date on the clock next to it are the same calendar. Without it
 * the server used UTC, which is a different day from the viewer's for several hours around local midnight.
 */
export function clientTimezone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'
  } catch {
    return 'UTC'
  }
}
