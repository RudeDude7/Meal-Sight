import { useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'

import { getHealth } from '@/api/health'
import { BackendStatusContext } from '@/lib/backendStatusContext'
import type { BackendPhase } from '@/lib/backendStatusContext'
import type { HealthReport } from '@/types/health'

const WAKING_POLL_MS = 4000
const READY_POLL_MS = 15000
// A host that holds the first request while it starts (Render does) answers only once the service is up, so give
// each probe long enough to catch that answer; a probe that times out is simply retried.
const PROBE_TIMEOUT_MS = 20000
const SLOW_FIRST_ANSWER_MS = 3000
// One failed probe after a healthy one is a blip; two in a row means the backend really went away.
const FAILURES_BEFORE_WAKING = 2

function isHealthReport(body: unknown): body is HealthReport {
  return body !== null && typeof body === 'object' && 'mcp_servers' in body
}

/**
 * Polls GET /health. While the backend is not answering (a sleeping free-tier host returns an HTML wake
 * page, a timeout or a network error, never a health report) the phase is 'waking' and the UI says so,
 * retrying every few seconds, instead of showing an error. Once healthy it keeps polling slowly while the
 * tab is visible so the demo notice can show how many recommendations are already in progress. A 503 that
 * still carries a health report counts as reachable: the backend is up, a provider is just degraded.
 */
export function BackendStatusProvider({ children }: { children: ReactNode }) {
  const [phase, setPhase] = useState<BackendPhase>('checking')
  const [health, setHealth] = useState<HealthReport | null>(null)
  // When this page began waiting: the counter shows real elapsed time, not time since the first probe gave up.
  const [waitStartedAt] = useState(() => Date.now())
  const [now, setNow] = useState(() => Date.now())
  const failures = useRef(0)

  useEffect(() => {
    let cancelled = false
    let timer: ReturnType<typeof setTimeout> | undefined

    async function probe(): Promise<void> {
      const controller = new AbortController()
      const abortTimer = setTimeout(() => controller.abort(), PROBE_TIMEOUT_MS)
      let reachable = false
      let stillStarting = false
      try {
        const body: unknown = await getHealth(controller.signal)
        if (isHealthReport(body)) {
          reachable = true
          if (!cancelled) {
            setHealth(body)
            // The process answers but may still be starting its MCP servers in the background ('starting'), or
            // may have given up ('failed'). Both are visible states, not "ready".
            setPhase(
              body.status === 'starting' ? 'waking' : body.status === 'failed' ? 'failed' : 'ready',
            )
            stillStarting = body.status === 'starting'
          }
        }
      } catch {
        // network error, abort, or a non-JSON wake page: treated as "not answering yet"
      } finally {
        clearTimeout(abortTimer)
      }
      if (cancelled) return
      if (reachable) {
        failures.current = 0
      } else {
        failures.current += 1
        if (failures.current >= FAILURES_BEFORE_WAKING || phaseIsNotReadyYet()) {
          setPhase('waking')
        }
      }
      const delay = reachable && !stillStarting ? READY_POLL_MS : WAKING_POLL_MS
      timer = setTimeout(() => {
        if (reachable && !stillStarting && document.visibilityState === 'hidden') {
          // do not poll a backgrounded tab; check again when it comes back
          const onVisible = (): void => {
            document.removeEventListener('visibilitychange', onVisible)
            void probe()
          }
          document.addEventListener('visibilitychange', onVisible)
          return
        }
        void probe()
      }, delay)
    }

    // 'checking' (first probe) counts as not-ready: one failure already means the backend is not up.
    function phaseIsNotReadyYet(): boolean {
      return phaseRef.current !== 'ready'
    }

    // A host that holds the first request while it starts leaves the first probe pending for a long time. After a
    // few seconds with no answer the visitor is told what is happening instead of seeing a silent page.
    const slowStart = setTimeout(() => {
      if (!cancelled && phaseRef.current === 'checking') setPhase('waking')
    }, SLOW_FIRST_ANSWER_MS)

    void probe()
    return () => {
      cancelled = true
      clearTimeout(slowStart)
      if (timer) clearTimeout(timer)
    }
  }, [])

  const phaseRef = useRef<BackendPhase>('checking')
  useEffect(() => {
    phaseRef.current = phase
  }, [phase])

  useEffect(() => {
    if (phase !== 'waking') return
    const tick = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(tick)
  }, [phase])

  const secondsWaiting =
    phase === 'waking' ? Math.max(0, Math.round((now - waitStartedAt) / 1000)) : 0

  return (
    <BackendStatusContext.Provider value={{ phase, health, secondsWaiting }}>
      {children}
    </BackendStatusContext.Provider>
  )
}
