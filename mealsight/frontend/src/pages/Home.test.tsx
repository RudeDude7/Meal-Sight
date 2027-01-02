import { act } from 'react'
import { createRoot } from 'react-dom/client'
import type { Root } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '@/api/client'
import { BrowserProfileProvider } from '@/lib/browserProfileProvider'
import { ONBOARDING_STORAGE_KEY } from '@/lib/browserProfile'
import { HOME_DRAFT_KEY, HOME_RUN_KEY, pantryFingerprint, type StoredRun } from '@/lib/homeState'
import { Home } from '@/pages/Home'
import type { RecommendationResult } from '@/types/recommendation'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const useWebSocket = vi.fn()
vi.mock('@/hooks/useWebSocket', () => ({ useWebSocket: (...a: unknown[]) => useWebSocket(...a) }))
const getPantry = vi.fn()
vi.mock('@/api/pantry', () => ({ getPantry: (...a: unknown[]) => getPantry(...a) }))
const getRecipe = vi.fn()
vi.mock('@/api/recipes', () => ({ getRecipe: (...a: unknown[]) => getRecipe(...a) }))
const postRecommend = vi.fn()
vi.mock('@/api/recommend', () => ({ postRecommend: (...a: unknown[]) => postRecommend(...a) }))
vi.mock('@/components/recommend/result/RecommendationResultView', () => ({
  RecommendationResultView: ({
    result,
    pantrySnapshotNote,
  }: {
    result: RecommendationResult
    pantrySnapshotNote?: string | null
  }) => (
    <div>
      <div data-testid="result-view">{result.final_response}</div>
      <div data-testid="snapshot-note">{pantrySnapshotNote ?? ''}</div>
    </div>
  ),
}))

const RESULT = {
  final_response: 'Cook the Pierogi',
  recipe_id: '53019',
  top_recommendation: { available: true, recipe_id: '53019' },
} as RecommendationResult

const PANTRY = [
  { name: 'egg', quantity: 3 },
  { name: 'flour', quantity: 1 },
]

const stored = (extra: Partial<StoredRun> = {}): StoredRun => ({
  sessionId: 's1',
  startedAt: new Date(Date.now() - 3 * 86_400_000).toISOString(),
  inputs: { text: 'something quick', photo: false, audio: false },
  status: 'complete',
  result: RESULT,
  completedAt: new Date(Date.now() - 3 * 86_400_000).toISOString(),
  pantryFingerprint: pantryFingerprint(PANTRY),
  ...extra,
})
const keep = (run: StoredRun): void =>
  localStorage.setItem(HOME_RUN_KEY, JSON.stringify({ version: 1, run }))

let root: Root | undefined
let host: HTMLElement | undefined

async function mount(): Promise<HTMLElement> {
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  await act(async () => {
    root?.render(
      <MemoryRouter>
        <BrowserProfileProvider>
          <Home />
        </BrowserProfileProvider>
      </MemoryRouter>,
    )
  })
  return host
}

beforeEach(() => {
  localStorage.clear()
  localStorage.setItem(ONBOARDING_STORAGE_KEY, 'done')
  useWebSocket.mockReset()
  useWebSocket.mockReturnValue({ messages: [], status: 'idle', result: null, error: null })
  getPantry.mockReset()
  getPantry.mockResolvedValue({ items: PANTRY, count: 2 })
  getRecipe.mockReset()
  getRecipe.mockResolvedValue({})
  postRecommend.mockReset()
})
afterEach(() => {
  if (root) act(() => root?.unmount())
  host?.remove()
  root = undefined
  host = undefined
  vi.restoreAllMocks()
})

const text = (page: HTMLElement, testId: string): string =>
  page.querySelector(`[data-testid="${testId}"]`)?.textContent ?? ''

describe('a finished recommendation comes back', () => {
  it('offers "Show steps" again when the steps were kept, and shows what the run said', async () => {
    const message = (type: string, extra: Record<string, unknown>) => ({
      type,
      session_id: 's1',
      timestamp: '2026-12-25T10:00:00Z',
      ...extra,
    })
    keep(
      stored({
        steps: [
          message('node_start', { node: 'validate_input', label: 'Checking your input' }),
          message('node_complete', { node: 'validate_input', duration_ms: 5 }),
          message('complete', { result: {} }),
        ] as unknown as StoredRun['steps'],
      }),
    )
    const page = await mount()

    const restoredTrace = page.querySelector('[data-testid="restored-trace"]')
    expect(restoredTrace).not.toBeNull()
    expect(restoredTrace?.textContent).toContain('Show steps')
  })

  it('has no steps control for a run kept before steps were kept, rather than an empty one', async () => {
    keep(stored())
    const page = await mount()
    expect(page.querySelector('[data-testid="restored-trace"]')).toBeNull()
  })

  it('is shown from what was kept, with no connection to the server, and says when it was made', async () => {
    keep(stored())
    const page = await mount()

    expect(text(page, 'result-view')).toBe('Cook the Pierogi')
    expect(text(page, 'restored-notice')).toContain('3 days ago')
    expect(text(page, 'restored-notice')).toContain('against your pantry as it was then')
    // Nothing to reattach to: the stream hook is told there is no session.
    expect(useWebSocket.mock.calls.every((call) => call[0] === null)).toBe(true)
  })

  it('says which service was left out of a result, instead of hiding it', async () => {
    keep(
      stored({
        result: {
          ...RESULT,
          service_notices: [
            'The profile and history service was unavailable, so recent meals, ratings and habits were not taken into account.',
          ],
        } as RecommendationResult,
      }),
    )
    const page = await mount()

    expect(text(page, 'service-notices')).toContain('profile and history service was unavailable')
  })

  it('shows a refusal with its reason, and no recommendation, when nothing sent could be used', async () => {
    keep(
      stored({
        result: {
          refusal:
            "I couldn't use what you sent. No speech was detected in your voice memo, so it was not used.",
          final_response: 'x',
        } as RecommendationResult,
      }),
    )
    const page = await mount()

    expect(text(page, 'refusal')).toContain('No speech was detected in your voice memo')
    expect(page.querySelector('[data-testid="result-view"]')).toBeNull()
    expect(page.textContent).toContain('Couldn’t use what you sent')
  })

  it('says so when the pantry has changed since it was made', async () => {
    getPantry.mockResolvedValue({ items: [{ name: 'egg', quantity: 1 }], count: 1 })
    keep(stored())
    const page = await mount()
    expect(text(page, 'restored-notice')).toContain('Your pantry has changed since')
  })

  it('tells the what-if on a brought-back result that its pantry is the saved one, when the pantry has changed', async () => {
    getPantry.mockResolvedValue({ items: [{ name: 'egg', quantity: 1 }], count: 1 })
    keep(stored())
    const page = await mount()
    expect(text(page, 'snapshot-note')).toContain('the pantry as it was when this was made')
    expect(text(page, 'snapshot-note')).toContain('3 days ago')
  })

  it('does the same when it cannot tell whether the pantry changed', async () => {
    getPantry.mockRejectedValue(new Error('offline'))
    keep(stored())
    const page = await mount()
    expect(text(page, 'snapshot-note')).toContain('not your pantry now')
  })

  it('says nothing to the what-if when the pantry is as it was', async () => {
    keep(stored())
    const page = await mount()
    expect(text(page, 'snapshot-note')).toBe('')
  })

  it('does not claim the pantry changed when it did not', async () => {
    keep(stored())
    const page = await mount()
    expect(text(page, 'restored-notice')).not.toContain('has changed')
  })

  it('hides the result and says the recipe is gone when the recipe no longer exists', async () => {
    getRecipe.mockRejectedValue(
      new ApiError(404, { code: 'not_found', message: 'gone', trace_id: null }),
    )
    keep(stored())
    const page = await mount()

    expect(text(page, 'restored-notice')).toContain('no longer in the recipe database')
    expect(page.querySelector('[data-testid="result-view"]')).toBeNull()
    expect(page.textContent).toContain('Start a new recommendation')
  })

  it('is dropped, and the visitor told, after a week', async () => {
    keep(stored({ completedAt: new Date(Date.now() - 9 * 86_400_000).toISOString() }))
    const page = await mount()
    expect(page.querySelector('[data-testid="result-view"]')).toBeNull()
    expect(text(page, 'dropped-note')).toContain('more than 7 days old')
    expect(localStorage.getItem(HOME_RUN_KEY)).toBeNull()
  })

  it('"Start a new recommendation" shows the form but deletes nothing: a misclick loses no result', async () => {
    // Found 2026-12-27: it deleted the stored result at once, even if no new request was ever sent.
    keep(stored())
    const page = await mount()
    const button = [...page.querySelectorAll('button')].find(
      (b) => b.textContent === 'Start a new recommendation',
    )
    await act(async () => button?.click())

    expect(localStorage.getItem(HOME_RUN_KEY)).not.toBeNull()
    expect(page.textContent).toContain("What's for dinner?")
    expect(text(page, 'last-result-kept')).toContain('still here until you leave this page')
  })

  it('leaving the page after "Start a new recommendation" discards the old result: it does not come back', async () => {
    // Found 2027-01-02: press it, go to the Pantry, come back, and the old result was showing again.
    keep(stored())
    const page = await mount()
    await act(async () => {
      ;[...page.querySelectorAll('button')]
        .find((b) => b.textContent === 'Start a new recommendation')
        ?.click()
    })
    expect(localStorage.getItem(HOME_RUN_KEY)).not.toBeNull() // still there while the page is open

    await act(async () => root?.unmount()) // go to another page
    expect(localStorage.getItem(HOME_RUN_KEY)).toBeNull()

    host?.remove()
    const back = await mount() // come back to Home
    expect(back.querySelector('[data-testid="result-view"]')).toBeNull()
    expect(back.querySelector('[data-testid="last-result-kept"]')).toBeNull()
    expect(back.textContent).toContain("What's for dinner?")
  })

  it('leaving the page WITHOUT pressing "Start a new recommendation" keeps the result, as before', async () => {
    keep(stored())
    await mount()
    await act(async () => root?.unmount())
    expect(localStorage.getItem(HOME_RUN_KEY)).not.toBeNull()
  })

  it('"Show it again" is not leaving: it brings the result back and it is kept afterwards', async () => {
    keep(stored())
    const page = await mount()
    await act(async () => {
      ;[...page.querySelectorAll('button')]
        .find((b) => b.textContent === 'Start a new recommendation')
        ?.click()
    })
    await act(async () => {
      ;[...page.querySelectorAll('button')].find((b) => b.textContent === 'Show it again')?.click()
    })
    expect(text(page, 'result-view')).toBe('Cook the Pierogi')
    expect(localStorage.getItem(HOME_RUN_KEY)).not.toBeNull()
    await act(async () => root?.unmount())
    expect(localStorage.getItem(HOME_RUN_KEY)).not.toBeNull()
  })

  it('"Show it again" brings the kept result back, exactly as coming back to the page does', async () => {
    keep(stored())
    const page = await mount()
    await act(async () => {
      ;[...page.querySelectorAll('button')]
        .find((b) => b.textContent === 'Start a new recommendation')
        ?.click()
    })
    await act(async () => {
      ;[...page.querySelectorAll('button')].find((b) => b.textContent === 'Show it again')?.click()
    })

    expect(text(page, 'result-view')).toBe('Cook the Pierogi')
    expect(page.querySelector('[data-testid="last-result-kept"]')).toBeNull()
  })

  it('the kept result is replaced only when a new run actually starts', async () => {
    keep(stored())
    postRecommend.mockResolvedValue({ session_id: 'new-run' })
    const page = await mount()
    await act(async () => {
      ;[...page.querySelectorAll('button')]
        .find((b) => b.textContent === 'Start a new recommendation')
        ?.click()
    })
    expect(JSON.parse(localStorage.getItem(HOME_RUN_KEY) ?? '{}').run.sessionId).toBe('s1')

    const input = page.querySelector('textarea') as HTMLTextAreaElement
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')?.set?.call(
        input,
        'something quick',
      )
      input.dispatchEvent(new Event('input', { bubbles: true }))
    })
    await act(async () => {
      ;[...page.querySelectorAll('button')]
        .find((b) => b.textContent === 'Get a recommendation')
        ?.click()
    })

    expect(JSON.parse(localStorage.getItem(HOME_RUN_KEY) ?? '{}').run.sessionId).toBe('new-run')
  })
})

describe('leaving mid-run and coming back', () => {
  it('reattaches to the run instead of orphaning it', async () => {
    keep(
      stored({
        status: 'running',
        result: undefined,
        completedAt: undefined,
        startedAt: new Date(Date.now() - 20_000).toISOString(),
      }),
    )
    const page = await mount()

    expect(useWebSocket.mock.calls.some((call) => call[0] === 's1')).toBe(true)
    expect(page.textContent).toContain('Working on it')
    expect(page.textContent).not.toContain("What's for dinner?")
  })

  it('keeps the finished result when the run completes while the page is open', async () => {
    keep(
      stored({
        status: 'running',
        result: undefined,
        completedAt: undefined,
        startedAt: new Date(Date.now() - 20_000).toISOString(),
      }),
    )
    useWebSocket.mockReturnValue({ messages: [], status: 'closed', result: RESULT, error: null })
    await mount()

    const kept = JSON.parse(localStorage.getItem(HOME_RUN_KEY) ?? '{}').run
    expect(kept.status).toBe('complete')
    expect(kept.result.final_response).toBe('Cook the Pierogi')
    expect(kept.completedAt).toBeTruthy()
  })

  it('says a run the server no longer holds is gone, in plain words', async () => {
    keep(
      stored({
        status: 'running',
        result: undefined,
        completedAt: undefined,
        startedAt: new Date(Date.now() - 5 * 60_000).toISOString(),
      }),
    )
    useWebSocket.mockReturnValue({
      messages: [],
      status: 'closed',
      result: null,
      error: 'No such session.',
    })
    const page = await mount()
    expect(page.textContent).toContain('did not finish here')
    expect(page.textContent).not.toContain('No such session')
  })

  it('does not even try to reattach to a run older than the server keeps', async () => {
    keep(
      stored({
        status: 'running',
        result: undefined,
        completedAt: undefined,
        startedAt: new Date(Date.now() - 3 * 3_600_000).toISOString(),
      }),
    )
    const page = await mount()
    expect(useWebSocket.mock.calls.every((call) => call[0] === null)).toBe(true)
    expect(page.textContent).toContain('did not finish here')
  })
})

describe('the request being typed', () => {
  it('comes back after leaving and returning', async () => {
    localStorage.setItem(HOME_DRAFT_KEY, JSON.stringify('a quick pasta'))
    const page = await mount()
    expect((page.querySelector('textarea') as HTMLTextAreaElement).value).toBe('a quick pasta')
  })
})

describe('with storage blocked', () => {
  it('still works, and says a finished recommendation will not be kept', async () => {
    postRecommend.mockResolvedValue({ session_id: 'new' })
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new DOMException('blocked', 'SecurityError')
    })
    const page = await mount()
    const area = page.querySelector('textarea') as HTMLTextAreaElement
    const set = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')?.set
    await act(async () => {
      set?.call(area, 'something quick')
      area.dispatchEvent(new Event('input', { bubbles: true }))
    })
    const go = [...page.querySelectorAll('button')].find(
      (b) => b.textContent === 'Get a recommendation',
    )
    await act(async () => go?.click())

    expect(page.textContent).toContain('Working on it')
    expect(text(page, 'storage-note')).toContain('not keeping the recommendation')
  })
})

describe('the headline of a result that was not cookable', () => {
  const heading = (page: HTMLElement): string => page.querySelector('section h2')?.textContent ?? ''

  it('does not announce that nothing matched when it found and named the closest recipe', async () => {
    keep(
      stored({
        result: {
          final_response: 'x',
          top_recommendation: { available: false },
          closest_recipe: { recipe_id: 'r9', name: 'Baingan Bharta' },
        } as RecommendationResult,
      }),
    )
    const page = await mount()
    expect(heading(page)).toBe('Nothing you can cook yet')
  })

  it('keeps "No match this time" for the run that found nothing', async () => {
    keep(
      stored({
        result: {
          final_response: 'x',
          top_recommendation: { available: false },
        } as RecommendationResult,
      }),
    )
    const page = await mount()
    expect(heading(page)).toBe('No match this time')
  })
})

describe('a first visit', () => {
  it('opens on what the app does and offers setup as a card, never as a gate', async () => {
    localStorage.removeItem(ONBOARDING_STORAGE_KEY)
    const page = await mount()
    expect(text(page, 'pitch')).toContain('Photograph your fridge')
    expect(page.querySelector('[data-testid="setup-card"]')).not.toBeNull()
    expect(page.textContent).not.toContain('Step 1 of 3')
    expect(
      [...page.querySelectorAll('button')].some((b) => b.textContent === 'Get a recommendation'),
    ).toBe(true)
  })

  it('stops offering setup once it has been put off', async () => {
    const page = await mount() // onboarding is already marked done by the test's setup
    expect(page.querySelector('[data-testid="setup-card"]')).toBeNull()
  })
})

describe('before anything is uploaded', () => {
  it('says where photos and voice go, ahead of the photo and voice inputs, with a link to the statement', async () => {
    const page = await mount()
    const note = page.querySelector('[data-testid="upload-privacy-note"]') as HTMLElement
    expect(note.textContent).toContain('photos go to Mistral and voice to Groq')
    expect(note.textContent).toContain('shared and not private')
    const link = note.querySelector('a') as HTMLAnchorElement
    expect(link.href).toContain('SECURITY_AND_PRIVACY.md')
    expect(link.rel).toContain('noopener')
    const fileInput = page.querySelector('input[type="file"]') as HTMLElement
    expect(note.compareDocumentPosition(fileInput) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })
})
