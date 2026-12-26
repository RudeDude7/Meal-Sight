import { Strip } from '@/components/primitives/Strip'
import { Well } from '@/components/primitives/Well'
import { useBackendStatus } from '@/lib/backendStatusContext'

/** After this long the notice stops saying "about a minute": the honest message becomes "longer than usual". */
const LONGER_THAN_USUAL_AFTER_SECONDS = 90

const BLOCKED_MESSAGE =
  'Requests to the backend look blocked in this browser, perhaps by an ad blocker or privacy shield. Try turning it off for this site, or use another browser. This page keeps checking.'

/**
 * Shown only while the backend is not answering. A free host stops an idle service (after about 15 minutes
 * without visitors on Render's free tier) and starts it again on the next request, and a small CPU share makes
 * that start slow. It is expected, not a failure, and this page retries by itself and never gives up. Written
 * like the rate-limit notice: it says WHY the wait is happening and what happens next. Reuses the Strip (a
 * ticking elapsed-seconds stamp plus a plain message), the same pattern the pipeline view uses for a step
 * that is still running.
 */
export function BackendWakingNotice() {
  const { phase, secondsWaiting, health } = useBackendStatus()
  if (phase === 'failed') {
    const error = health?.startup?.last_error
    return (
      <Well className="mb-6 px-3 py-1">
        <div role="alert">
          <Strip
            timestamp="!"
            message={`The demo backend is running but could not start its components${error ? ` (${error})` : ''}. It needs a restart. This page keeps checking.`}
          />
        </div>
      </Well>
    )
  }
  if (phase === 'blocked') {
    return (
      <Well className="mb-6 px-3 py-1">
        <div role="alert">
          <Strip timestamp="!" message={BLOCKED_MESSAGE} />
        </div>
      </Well>
    )
  }
  if (phase !== 'waking') return null
  // The server answered but is still bringing up its components in the background (a real, different cause from
  // a sleeping host), so say that and show its own elapsed time.
  // The page's own clock, not the server's: the server's counter restarts when it moves from loading its code to
  // starting its components, which would make the number jump backwards.
  const message =
    health?.status === 'starting'
      ? 'The server is up but still starting; the free host gives it little CPU, so this can take several minutes.'
      : secondsWaiting < LONGER_THAN_USUAL_AFTER_SECONDS
        ? "The demo backend isn't answering yet. If it was idle, the free host stops it and starts it again on the next request, which takes about a minute; if it was running a moment ago, it may have restarted or stopped. This page keeps checking."
        : "Still not answering. A cold start on this free host can take several minutes; if it stays down, the demo may need a restart. This page keeps checking, so there's no need to reload."
  return (
    <Well className="mb-6 px-3 py-1">
      <div role="status">
        <Strip timestamp={`${secondsWaiting}s`} message={message} />
      </div>
    </Well>
  )
}
