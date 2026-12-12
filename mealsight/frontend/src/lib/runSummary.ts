import type { WSMessage } from '@/types/websocket'

export interface RunSummary {
  /** First message to the completion message, from the backend's own timestamps; null while unfinished. */
  seconds: number | null
  /** Distinct pipeline nodes that reported completion. */
  steps: number
}

/**
 * What a finished run did, from its own message log: how long it took and how many pipeline steps ran. The
 * duration is the backend's wall clock between the first message and the "complete" message, so it matches
 * what the run actually cost and does not depend on when this browser tab connected.
 */
export function summarizeRun(messages: WSMessage[]): RunSummary {
  const completed = new Set<string>()
  for (const message of messages) {
    if (message.type === 'node_complete') completed.add(message.node)
  }
  const first = messages[0]
  const done = messages.find((m) => m.type === 'complete')
  let seconds: number | null = null
  if (first && done) {
    const elapsed = (Date.parse(done.timestamp) - Date.parse(first.timestamp)) / 1000
    if (Number.isFinite(elapsed) && elapsed >= 0) seconds = elapsed
  }
  return { seconds, steps: completed.size }
}

export function describeCompletedRun(summary: RunSummary): string {
  const steps = `${summary.steps} ${summary.steps === 1 ? 'step' : 'steps'}`
  return summary.seconds === null
    ? `Completed across ${steps}`
    : `Completed in ${summary.seconds.toFixed(1)}s across ${steps}`
}
