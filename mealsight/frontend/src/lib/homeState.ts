import { isObject, readJson, removeKey, writeJson, type WriteOutcome } from '@/lib/persist'
import type { CookResponse } from '@/types/cook'
import type { RecommendationResult } from '@/types/recommendation'
import type { WSMessage } from '@/types/websocket'

/** The request being typed. Cheap to lose but annoying: kept (in this browser) until it is sent or cleared. */
export const HOME_DRAFT_KEY = 'mealsight.home.draft.v1'
/** The last recommendation run: still running, finished, or failed. One only; a new run replaces it. */
export const HOME_RUN_KEY = 'mealsight.home.run.v1'

/** A finished run is kept this long, then dropped on the next visit (and the visitor is told). */
export const RESULT_KEEP_DAYS = 7
/** The server keeps a run for an hour (SESSION_TTL_SECONDS); past that a run cannot be reattached to. */
export const SERVER_SESSION_MINUTES = 60

export interface StoredRun {
  sessionId: string
  startedAt: string
  /** What was sent, in words: the files themselves cannot be kept. */
  inputs: { text: string; photo: boolean; audio: boolean }
  status: 'running' | 'complete' | 'error'
  /** complete only */
  result?: RecommendationResult
  completedAt?: string
  /** error only */
  error?: string
  /** A fingerprint of the pantry when the run finished, to tell later whether it has changed. */
  pantryFingerprint?: string | null
  /**
   * What the run said while it ran (the steps shown live), kept so a restored result can open them again behind
   * "Show steps". Without the model's token-by-token text, which is long and not part of the steps. Absent on a
   * run kept before this existed.
   */
  steps?: WSMessage[]
  /** The receipt, once the recommended meal was logged as cooked: so it is never offered twice. */
  cooked?: CookResponse
}

export function loadDraft(): string {
  return readJson(HOME_DRAFT_KEY, 'local', (v) => (typeof v === 'string' ? v : null)) ?? ''
}

export function saveDraft(text: string): WriteOutcome {
  if (text === '') {
    removeKey(HOME_DRAFT_KEY, 'local')
    return 'ok'
  }
  return writeJson(HOME_DRAFT_KEY, text, 'local')
}

function checkRun(value: unknown): StoredRun | null {
  if (!isObject(value) || value.version !== 1 || !isObject(value.run)) return null
  const run = value.run
  if (typeof run.sessionId !== 'string' || typeof run.startedAt !== 'string') return null
  if (run.status !== 'running' && run.status !== 'complete' && run.status !== 'error') return null
  if (run.status === 'complete' && !isObject(run.result)) return null
  const inputs = isObject(run.inputs) ? run.inputs : {}
  return {
    ...(run as unknown as StoredRun),
    inputs: {
      text: typeof inputs.text === 'string' ? inputs.text : '',
      photo: inputs.photo === true,
      audio: inputs.audio === true,
    },
  }
}

export type LoadedRun = { run: StoredRun; dropped: null } | { run: null; dropped: 'old' | null }

/** The stored run, or none. A finished run older than RESULT_KEEP_DAYS is removed and reported as dropped. */
export function loadRun(now: Date = new Date()): LoadedRun {
  const run = readJson(HOME_RUN_KEY, 'local', checkRun)
  if (!run) return { run: null, dropped: null }
  const finished = run.completedAt ?? run.startedAt
  const ageDays = (now.getTime() - new Date(finished).getTime()) / 86_400_000
  if (run.status !== 'running' && ageDays > RESULT_KEEP_DAYS) {
    removeKey(HOME_RUN_KEY, 'local')
    return { run: null, dropped: 'old' }
  }
  return { run, dropped: null }
}

export function saveRun(run: StoredRun): WriteOutcome {
  return writeJson(HOME_RUN_KEY, { version: 1, run }, 'local')
}

export function clearRun(): void {
  removeKey(HOME_RUN_KEY, 'local')
}

/** A run that was still going when the page was left, but is past what the server keeps. */
export function runIsLost(run: StoredRun, now: Date = new Date()): boolean {
  if (run.status !== 'running') return false
  return (now.getTime() - new Date(run.startedAt).getTime()) / 60_000 > SERVER_SESSION_MINUTES
}

/** "today at 14:02", "3 days ago": when the recommendation was made, in the reader's own words. */
export function describeAge(iso: string, now: Date = new Date()): string {
  const made = new Date(iso)
  const days = Math.floor((now.getTime() - made.getTime()) / 86_400_000)
  const time = made.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
  const date = made.toLocaleDateString([], { weekday: 'short', month: 'short', day: 'numeric' })
  if (days < 1 && made.toDateString() === now.toDateString()) return `today at ${time}`
  return `${date}, ${time} (${days < 1 ? 'yesterday' : `${days} day${days === 1 ? '' : 's'} ago`})`
}

/** A short, stable fingerprint of the pantry: what is in it and how much, so a change is noticed. */
export function pantryFingerprint(items: { name: string; quantity: number | null }[]): string {
  const text = items
    .map((i) => `${i.name}:${i.quantity ?? ''}`)
    .sort()
    .join('|')
  let hash = 5381
  for (let i = 0; i < text.length; i += 1) hash = ((hash << 5) + hash + text.charCodeAt(i)) | 0
  return (hash >>> 0).toString(16)
}

/**
 * The result as it is kept: everything the result view reads, and nothing it does not. The step-by-step trace of the
 * run (60% of the payload, mostly the log of every tool call) is only shown live, and the view reads just the chosen
 * recipe's ranking from its last entry, so that is all that is stored, and the streamed text lines are dropped.
 */
/** The messages worth keeping as a run's steps: everything the live view shows except the model's own text stream. */
export function stepsToKeep(messages: WSMessage[]): WSMessage[] {
  return messages.filter((m) => m.type !== 'stream_token')
}

export function slimResult(result: RecommendationResult): RecommendationResult {
  const { stream_messages: _streamed, processing_trace: trace, ...rest } = result
  void _streamed
  const chosen = result.recipe_id ?? result.top_recommendation?.recipe_id
  const last = trace?.at(-1)
  if (!last) return rest
  return {
    ...rest,
    processing_trace: [
      { ranking: last.ranking.filter((entry) => entry.recipe_id === chosen) } as typeof last,
    ],
  }
}
