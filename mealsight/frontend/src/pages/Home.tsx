import { useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'

import { getPantry } from '@/api/pantry'
import { getRecipe } from '@/api/recipes'
import { postRecommend } from '@/api/recommend'
import { ApiError } from '@/api/client'
import { finishKept } from '@/api/kept'
import { CookThis } from '@/components/recommend/result/CookThis'
import { KeepRecommendation } from '@/components/kept/KeepRecommendation'
import { KeptCard } from '@/components/kept/KeptCard'
import { Button } from '@/components/primitives/Button'
import { DemoNotice } from '@/components/recommend/DemoNotice'
import { SetupCard } from '@/components/onboarding/SetupCard'
import { PhotoInput } from '@/components/recommend/PhotoInput'
import { UploadPrivacyNote } from '@/components/recommend/UploadPrivacyNote'
import { RestoredNotice } from '@/components/recommend/RestoredNotice'
import { ProcessingTrace } from '@/components/recommend/ProcessingTrace'
import { RecommendationResultView } from '@/components/recommend/result/RecommendationResultView'
import { TextInput } from '@/components/recommend/TextInput'
import { VoiceInput } from '@/components/recommend/VoiceInput'
import { useWebSocket } from '@/hooks/useWebSocket'
import { keepRequestFor } from '@/lib/kept'
import { useKept } from '@/lib/useKept'
import { useBackendStatus } from '@/lib/backendStatusContext'
import { profileToRequestField } from '@/lib/browserProfile'
import { useBrowserProfile } from '@/lib/browserProfileContext'
import {
  RESULT_KEEP_DAYS,
  clearRun,
  describeAge,
  loadDraft,
  loadRun,
  pantryFingerprint,
  runIsLost,
  saveDraft,
  slimResult,
  stepsToKeep,
  saveRun,
  type StoredRun,
} from '@/lib/homeState'
import { MAX_TEXT_LENGTH } from '@/lib/inputLimits'
import { INPUT_ACCURACY_NOTE } from '@/lib/pantryNotice'
import type { CookResponse } from '@/types/cook'
import { Ticket } from '@/components/primitives/Ticket'

type AppState = 'idle' | 'submitting' | 'streaming' | 'complete' | 'error'

const RUN_GONE =
  'That run was started on an earlier visit and did not finish here: this demo keeps a run for an hour, and a restart clears it. Start a new recommendation.'

/** The server's own "No such session." means the run is gone (expired, or the server restarted), in plain words. */
const friendly = (message: string | null): string | null =>
  message === 'No such session.' ? RUN_GONE : message

function disabledReason(photo: File | null, audio: File | null, text: string): string | null {
  if (photo || audio) return null
  const trimmed = text.trim()
  if (trimmed.length === 0) {
    return 'Add a photo, voice memo, or description to get a recommendation.'
  }
  if (text.length > MAX_TEXT_LENGTH) {
    return `Your description is over the ${MAX_TEXT_LENGTH} character limit — trim it, or add a photo or voice memo instead.`
  }
  return null
}

/**
 * The page, remounted by `onShowLast`: "Show it again" after "Start a new recommendation" brings the stored run back
 * exactly as arriving on the page does (loadRun), so there is one way a kept result comes back, not two.
 */
export function Home() {
  const [epoch, setEpoch] = useState(0)
  return <HomeInner key={epoch} onShowLast={() => setEpoch((n) => n + 1)} />
}

function HomeInner({ onShowLast }: { onShowLast: () => void }) {
  // What this browser kept from the last visit: the request being typed, and the last run (running, finished or
  // failed). Read once, here; everything after is written back as it changes (see lib/homeState.ts).
  const [loaded] = useState(() => loadRun())
  const restored = loaded.run
  const lost = restored !== null && runIsLost(restored)
  const [photo, setPhoto] = useState<File | null>(null)
  const [audio, setAudio] = useState<File | null>(null)
  const [text, setText] = useState(() => loadDraft())
  const [appState, setAppState] = useState<AppState>(() =>
    !restored
      ? 'idle'
      : lost || restored.status === 'error'
        ? 'error'
        : restored.status === 'complete'
          ? 'complete'
          : 'streaming',
  )
  const [sessionId, setSessionId] = useState<string | null>(restored?.sessionId ?? null)
  const [submitError, setSubmitError] = useState<string | null>(null)
  // A run still going when the page was left is reattached to: the server replays what it has buffered. A run that
  // had already ended is shown from what was kept, with no connection at all.
  const [live, setLive] = useState(() => !restored || (restored.status === 'running' && !lost))
  const [keptNote, setKeptNote] = useState<string | null>(null)
  const [droppedNote, setDroppedNote] = useState(loaded.dropped === 'old')
  const [cookedReceipt, setCookedReceipt] = useState<CookResponse | undefined>(restored?.cooked)
  const [recheck, setRecheck] = useState<{
    pantryChanged: boolean | null
    recipeGone: boolean
  } | null>(null)
  const runRef = useRef<StoredRun | null>(restored)
  // The recommendation being worked toward (shared on the server), which may or may not be the one on screen.
  const kept = useKept()
  const [keptCooked, setKeptCooked] = useState<CookResponse | null>(null)
  const [dropNote, setDropNote] = useState<string | null>(null)

  const ws = useWebSocket(appState !== 'idle' && live ? sessionId : null)
  const backend = useBackendStatus()
  const { profile: browserProfile, onboarding } = useBrowserProfile()
  const staticRun = live ? null : restored
  const result = ws.result ?? staticRun?.result ?? null
  const runError = friendly(ws.error) ?? staticRun?.error ?? (lost ? RUN_GONE : null)

  const remember = (run: StoredRun): void => {
    discardOnLeave.current = false // a new run replaces the old one, so there is nothing left to discard
    runRef.current = run
    const outcome = saveRun(run)
    setKeptNote(
      outcome === 'ok'
        ? null
        : 'This browser is not keeping the recommendation (storage is blocked or full), so it will be lost if you leave this page.',
    )
  }

  const blockedReason = useMemo(() => disabledReason(photo, audio, text), [photo, audio, text])
  const isBusy = appState === 'submitting' || appState === 'streaming'
  const backendWaking =
    backend.phase === 'waking' || backend.phase === 'failed' || backend.phase === 'blocked'
  const canSubmit = blockedReason === null && !isBusy && !backendWaking

  // Session-level transitions driven by the WebSocket's own terminal
  // messages: a "complete" message means the run finished (ws.result
  // populated), an "error" message (or the socket giving up on
  // reconnecting) means it didn't — either way that's a real state
  // transition, not something to derive inline during render.
  useEffect(() => {
    if (appState !== 'streaming') return
    if (ws.result) setAppState('complete')
    else if (ws.error) setAppState('error')
  }, [appState, ws.result, ws.error])

  // A run that ends while this page is open is kept, so leaving and coming back (or closing the browser) does not
  // lose it. The pantry fingerprint is added a moment later, so a restored recommendation can say whether the pantry
  // has changed since.
  useEffect(() => {
    const run = runRef.current
    if (!live || !run || run.sessionId !== sessionId) return
    if (appState === 'complete' && ws.result && run.status !== 'complete') {
      const done: StoredRun = {
        ...run,
        status: 'complete',
        result: slimResult(ws.result),
        steps: stepsToKeep(ws.messages),
        completedAt: new Date().toISOString(),
      }
      remember(done)
      getPantry()
        .then((pantry) => {
          if (runRef.current?.sessionId === done.sessionId)
            remember({ ...runRef.current, pantryFingerprint: pantryFingerprint(pantry.items) })
        })
        .catch(() => undefined)
    } else if (appState === 'error' && ws.error && run.status === 'running') {
      remember({
        ...run,
        status: 'error',
        error: friendly(ws.error) ?? ws.error,
        completedAt: new Date().toISOString(),
      })
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [appState, ws.result, ws.error])

  // The request being typed is kept (after a short pause, not on every key).
  useEffect(() => {
    if (appState !== 'idle') return
    const timer = setTimeout(() => saveDraft(text), 400)
    return () => clearTimeout(timer)
  }, [text, appState])

  // A recommendation brought back from storage is checked against now: is its recipe still there, and has the
  // pantry changed since. Both are shown, never silently acted on.
  useEffect(() => {
    if (live || !restored || restored.status !== 'complete' || !restored.result) return
    let current = true
    const recipeId = restored.result.recipe_id ?? restored.result.top_recommendation?.recipe_id
    const gone = recipeId
      ? getRecipe(recipeId).then(
          () => false,
          (err: unknown) => err instanceof ApiError && err.status === 404,
        )
      : Promise.resolve(false)
    const changed = getPantry().then(
      (pantry) =>
        restored.pantryFingerprint
          ? pantryFingerprint(pantry.items) !== restored.pantryFingerprint
          : null,
      () => null,
    )
    void Promise.all([gone, changed]).then(([recipeGone, pantryChanged]) => {
      if (current) setRecheck({ recipeGone, pantryChanged })
    })
    return () => {
      current = false
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  async function handleSubmit(): Promise<void> {
    setSubmitError(null)
    setAppState('submitting')
    try {
      const accepted = await postRecommend({
        image: photo ?? undefined,
        audio: audio ?? undefined,
        text,
        profile: profileToRequestField(browserProfile),
      })
      setLive(true)
      setSessionId(accepted.session_id)
      setAppState('streaming')
      setLastKept(false)
      setDroppedNote(false)
      setCookedReceipt(undefined)
      setRecheck(null)
      saveDraft('')
      remember({
        sessionId: accepted.session_id,
        startedAt: new Date().toISOString(),
        inputs: { text, photo: photo !== null, audio: audio !== null },
        status: 'running',
      })
    } catch (err) {
      setSubmitError(err instanceof ApiError ? err.message : 'Could not start a recommendation.')
      setAppState('idle')
    }
  }

  // The stored run is NOT deleted by "Start a new recommendation": it stays until a new run actually starts and
  // replaces it (remember), so a misclick loses nothing and the previous result can be shown again from the form.
  // It is also not kept past this visit: pressing "Start a new recommendation" is a decision to move on, so if the
  // page is left (another page, a reload, closing the tab) while the old result is still only "kept for a
  // misclick", it is discarded then. Found 2027-01-02: it came back on returning to Home.
  const [lastKept, setLastKept] = useState(false)
  const discardOnLeave = useRef(false)
  useEffect(() => {
    const discard = (): void => {
      if (discardOnLeave.current) clearRun()
    }
    window.addEventListener('pagehide', discard)
    return () => {
      window.removeEventListener('pagehide', discard)
      discard()
    }
  }, [])

  function handleStartNew(): void {
    discardOnLeave.current = runRef.current !== null
    setLastKept(runRef.current !== null)
    runRef.current = null
    saveDraft('')
    setLive(true)
    setKeptNote(null)
    setCookedReceipt(undefined)
    setRecheck(null)
    setPhoto(null)
    setAudio(null)
    setText('')
    setSessionId(null)
    setSubmitError(null)
    setAppState('idle')
  }

  const showInputs = appState === 'idle' || appState === 'submitting'
  const showStream = appState === 'streaming' || appState === 'complete' || appState === 'error'
  // top_recommendation.available is the backend's own real signal for
  // "considered everything, nothing was cookable" (reason.py) — never
  // inferred from final_response being empty or absent.
  const recommendationAvailable = result?.top_recommendation?.available

  // showInputs and showStream are mutually exclusive by construction
  // (idle/submitting vs. streaming/complete/error never overlap) — a
  // two-column grid here always rendered exactly one child, permanently
  // leaving the second column empty and full-height on anything wider
  // than a phone, unlike every other page's single full-width section
  // in the shared 960px column. A plain stack matches them.
  const isKeptRun = kept.status?.kept?.session_id === sessionId && sessionId !== null
  const keepOffer =
    appState === 'complete' && result && sessionId && !isKeptRun
      ? keepRequestFor(result, sessionId)
      : null

  return (
    <div className="flex flex-col gap-6">
      {kept.status?.kept && (
        <KeptCard
          status={kept.status}
          // The recommendation on screen has its own Cook and its own recipe when it is the kept one.
          showCook={!(isKeptRun && appState === 'complete' && recommendationAvailable)}
          showRecipeToggle={!(isKeptRun && appState === 'complete')}
          showGroceryLink
          onChanged={() => void kept.refresh()}
          onDropped={(removed) => {
            setDropNote(
              `Dropped. ${removed.length} item${removed.length === 1 ? '' : 's'} nothing had been bought for left your grocery list.`,
            )
            void kept.refresh()
          }}
          onCooked={(receipt) => {
            setKeptCooked(receipt)
            void finishKept().finally(() => void kept.refresh())
          }}
        />
      )}
      {keptCooked && kept.status?.kept == null && (
        <Ticket padding="compact">
          <CookThis recipeId="" defaultServings={1} cuisine={null} cooked={keptCooked} />
        </Ticket>
      )}
      {dropNote && (
        <p className="text-label text-steel-400" data-testid="kept-drop-note">
          {dropNote}
        </p>
      )}
      {showInputs && (
        <section className="rounded-sm bg-paper-raised p-6">
          <h1 className="text-title text-ink-900">What's for dinner?</h1>
          <p className="mt-2 text-body-lg text-ink-900" data-testid="pitch">
            Photograph your fridge, say what you have, or describe what you are craving. MealSight
            finds one recipe you can cook now, or tells you exactly what it would take.
          </p>

          {lastKept && !isBusy && (
            <div
              className="mt-4 flex flex-wrap items-center gap-3 rounded-sm bg-paper-1 p-3"
              data-testid="last-result-kept"
            >
              <p className="text-label text-ink-600">
                Your last recommendation is still here until you leave this page.
              </p>
              <Button
                variant="ghost"
                onClick={() => {
                  discardOnLeave.current = false // bringing it back remounts the page: that is not leaving
                  onShowLast()
                }}
              >
                Show it again
              </Button>
            </div>
          )}

          <div className="mt-6 flex flex-col gap-6">
            <UploadPrivacyNote />
            <PhotoInput file={photo} onChange={setPhoto} disabled={isBusy} />
            <VoiceInput file={audio} onChange={setAudio} disabled={isBusy} />
            <p className="text-label text-ink-600" data-testid="input-accuracy-note">
              {INPUT_ACCURACY_NOTE} Check the{' '}
              <Link to="/pantry" className="underline hover:text-ink-900">
                Pantry page
              </Link>
              .
            </p>
            <TextInput value={text} onChange={setText} disabled={isBusy} />
          </div>

          <div className="mt-6 flex flex-col gap-2">
            <DemoNotice />
            <Button variant="primary" onClick={handleSubmit} disabled={!canSubmit}>
              {appState === 'submitting' ? 'Starting…' : 'Get a recommendation'}
            </Button>
            {/* BLOCKED state pattern: a plain-language reason, no Stamp —
                nothing has happened yet to stamp, an action is simply
                unavailable until the reason is addressed. */}
            {blockedReason && appState === 'idle' && (
              <p className="text-label text-steel-400">{blockedReason}</p>
            )}
            {backendWaking && appState === 'idle' && (
              <p className="text-label text-steel-400">
                {backend.phase === 'failed'
                  ? 'The backend could not start its components, so a recommendation cannot run right now.'
                  : backend.phase === 'blocked'
                    ? 'Requests to the backend appear to be blocked by this browser, so a recommendation cannot run. See the notice above.'
                    : 'The backend is still waking up. This unlocks by itself as soon as it answers.'}
              </p>
            )}
            {submitError && <p className="text-label text-signal-negative">{submitError}</p>}
            {droppedNote && (
              <p className="text-label text-steel-400" data-testid="dropped-note">
                Your last recommendation was more than {RESULT_KEEP_DAYS} days old and was cleared.
              </p>
            )}
          </div>
        </section>
      )}

      {showInputs && onboarding === 'unseen' && <SetupCard />}

      {showStream && (
        <section className="rounded-sm bg-paper-raised p-6">
          <div className="flex items-center justify-between">
            <h2 className="text-heading text-ink-900">
              {appState === 'complete'
                ? result?.refusal
                  ? 'Couldn’t use what you sent'
                  : recommendationAvailable === false
                    ? result?.closest_recipe
                      ? 'Nothing you can cook yet'
                      : 'No match this time'
                    : 'Recommendation ready'
                : appState === 'error'
                  ? 'Something went wrong'
                  : 'Working on it…'}
            </h2>
            {live && ws.status === 'connecting' && appState === 'streaming' && (
              <span className="text-label text-signal-active">Reconnecting…</span>
            )}
          </div>

          {/* Keyed by session: a new run starts a fresh trace, collapsed state and all. */}
          {live && (
            <div className="mt-4">
              <ProcessingTrace
                key={sessionId}
                messages={ws.messages}
                running={appState === 'streaming'}
                completed={appState === 'complete'}
              />
            </div>
          )}

          {!live && restored && appState === 'complete' && (restored.steps ?? []).length > 0 && (
            <div className="mt-4" data-testid="restored-trace">
              <ProcessingTrace
                key={restored.sessionId}
                messages={restored.steps ?? []}
                running={false}
                completed
              />
            </div>
          )}

          {!live && restored && appState === 'complete' && (
            <div className="mt-4">
              <RestoredNotice
                madeAt={describeAge(restored.completedAt ?? restored.startedAt)}
                pantryChanged={recheck?.pantryChanged ?? null}
                recipeGone={recheck?.recipeGone ?? false}
              />
            </div>
          )}

          {appState === 'complete' && result?.refusal && (
            <div
              className="mt-4 rounded-sm border border-signal-negative/20 bg-signal-negative/10 px-3 py-2 text-body-lg text-signal-negative"
              data-testid="refusal"
            >
              {result.refusal}
            </div>
          )}

          {appState === 'complete' && (result?.service_notices ?? []).length > 0 && (
            <div className="mt-4 space-y-1" data-testid="service-notices">
              {(result?.service_notices ?? []).map((notice) => (
                <p key={notice} className="text-label text-signal-info">
                  {notice}
                </p>
              ))}
            </div>
          )}

          {appState === 'complete' &&
            !result?.refusal &&
            (result?.request_notes ?? []).length > 0 && (
              <div className="mt-4 space-y-1" data-testid="request-notes">
                <p className="text-label text-ink-900">About your request</p>
                {(result?.request_notes ?? []).map((note) => (
                  <p key={note} className="text-label text-signal-info">
                    {note}
                  </p>
                ))}
              </div>
            )}

          {keptNote && (
            <p className="mt-4 text-label text-signal-info" data-testid="storage-note">
              {keptNote}
            </p>
          )}

          {appState === 'error' && runError && (
            <div className="mt-4 rounded-sm border border-signal-negative/20 bg-signal-negative/10 px-3 py-2 text-body-lg text-signal-negative">
              {runError}
            </div>
          )}

          {keepOffer && !result?.refusal && !recheck?.recipeGone && sessionId && (
            <div className="mt-4">
              <KeepRecommendation
                result={result as NonNullable<typeof result>}
                sessionId={sessionId}
                current={kept.status}
                onKept={() => {
                  setDropNote(null)
                  void kept.refresh()
                }}
              />
            </div>
          )}

          {appState === 'complete' && result && !result.refusal && !recheck?.recipeGone && (
            <div className="mt-4">
              <RecommendationResultView
                result={result}
                runKey={sessionId ?? undefined}
                pantrySnapshotNote={
                  !live && restored && recheck !== null && recheck.pantryChanged !== false
                    ? `The what-if below uses the pantry as it was when this was made (${describeAge(restored.completedAt ?? restored.startedAt)}), not your pantry now. Ask again to have it use today's.`
                    : null
                }
                cooked={cookedReceipt}
                onCooked={(response) => {
                  setCookedReceipt(response)
                  if (runRef.current) remember({ ...runRef.current, cooked: response })
                  // Cooking the kept recipe fulfils the commitment.
                  if (isKeptRun) void finishKept().finally(() => void kept.refresh())
                }}
              />
            </div>
          )}

          {(appState === 'complete' || appState === 'error') && (
            <Button variant="secondary" onClick={handleStartNew} className="mt-6">
              Start a new recommendation
            </Button>
          )}
        </section>
      )}
    </div>
  )
}
