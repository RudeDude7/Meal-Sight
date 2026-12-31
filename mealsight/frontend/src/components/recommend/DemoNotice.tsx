import { Well } from '@/components/primitives/Well'
import { useBackendStatus } from '@/lib/backendStatusContext'

/**
 * Said BEFORE the visitor waits. The numbers come from GET /health (`demo`), which derives them from the
 * live rate-limit spec and the sessions currently running, so they stay true if the provider's limits
 * change. A photo recommendation makes three provider requests and a text-only one makes two; the first
 * is immediate and each further one waits for the next slot, so the floor is (requests - 1) x interval.
 * Plain notice, not a queue widget: everyone shares one limiter, so "N already running" is the whole story.
 */
export function DemoNotice() {
  const { health } = useBackendStatus()
  const demo = health?.demo
  const interval = demo?.seconds_between_requests ?? null
  const perMinute = demo?.requests_per_minute ?? null
  const active = demo?.active_runs ?? 0

  return (
    <Well className="px-3 py-2">
      <p className="text-label text-ink-600">
        <strong className="font-medium text-ink-900">This is a free demo:</strong>{' '}
        {perMinute !== null
          ? `the free AI tier allows ${perMinute} requests a minute and a text recommendation uses 2 (a photo 3), so the first is quick and the next may wait up to a minute.`
          : interval !== null
            ? `allow at least ${Math.round(interval)} seconds for text, ${Math.round(interval * 2)} with a photo.`
            : 'a recommendation can take a minute or more.'}{' '}
        {active > 0 ? `${active} already running ahead of you. ` : ''}What you save here is cleared
        when the demo restarts.
      </p>
      <details className="mt-1">
        <summary className="cursor-pointer text-label text-ink-600">Why the wait?</summary>
        <p className="mt-1 text-label text-ink-600">
          {perMinute !== null
            ? `The AI provider accepts ${perMinute} requests a minute, all at once; a text request makes two, a photo three. So a lone request goes straight through, and the next one waits until the oldest of those is a minute old.`
            : interval !== null
              ? `The AI provider lets one request start every ${Math.round(interval)} seconds; a text request makes two, a photo three.`
              : 'The AI provider’s free tier allows only a few requests a minute.'}{' '}
          The demo resets whenever it restarts.
        </p>
      </details>
    </Well>
  )
}
