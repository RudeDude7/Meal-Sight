import { Strip } from '@/components/primitives/Strip'
import { Well } from '@/components/primitives/Well'
import { useBackendStatus } from '@/lib/backendStatusContext'

/** After this long the notice stops saying "about a minute": the honest message becomes "longer than usual". */
const LONGER_THAN_USUAL_AFTER_SECONDS = 90

const BLOCKED_MESSAGE =
  'Requests to the backend appear to be blocked in this browser, for example by an extension such as an ad blocker or privacy shield. This is not the usual wait for the free host to wake up. Try turning off shields or blocking for this site, or open it in a different browser. This page keeps checking and will continue on its own once requests get through.'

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
      ? `The server is up and still starting its components. The free host gives it very little CPU, so this can take several minutes. This page will be ready on its own.`
      : secondsWaiting < LONGER_THAN_USUAL_AFTER_SECONDS
        ? 'Nothing is wrong: the free host stops this demo when nobody has used it for a while, and it is starting it again. That takes about a minute. This page will be ready on its own.'
        : 'Still starting. The free host gives this demo very little CPU, so a cold start can take several minutes. Still trying every few seconds, so there is no need to reload.'
  return (
    <Well className="mb-6 px-3 py-1">
      <div role="status">
        <Strip timestamp={`${secondsWaiting}s`} message={message} />
      </div>
    </Well>
  )
}
