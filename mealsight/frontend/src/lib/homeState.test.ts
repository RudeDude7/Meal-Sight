import { afterEach, describe, expect, it } from 'vitest'

import {
  HOME_RUN_KEY,
  RESULT_KEEP_DAYS,
  clearRun,
  describeAge,
  loadDraft,
  loadRun,
  pantryFingerprint,
  runIsLost,
  saveDraft,
  saveRun,
  slimResult,
  type StoredRun,
} from '@/lib/homeState'
import type { RecommendationResult } from '@/types/recommendation'

afterEach(() => localStorage.clear())

const NOW = new Date('2026-12-14T15:00:00')
const run = (extra: Partial<StoredRun> = {}): StoredRun => ({
  sessionId: 's1',
  startedAt: '2026-12-14T14:00:00',
  inputs: { text: 'something quick', photo: false, audio: false },
  status: 'complete',
  result: { final_response: 'x' } as RecommendationResult,
  completedAt: '2026-12-14T14:01:02',
  ...extra,
})

describe('the request being typed', () => {
  it('is kept, and dropped when empty', () => {
    saveDraft('pasta tonight')
    expect(loadDraft()).toBe('pasta tonight')
    saveDraft('')
    expect(loadDraft()).toBe('')
  })
})

describe('the stored run', () => {
  it('comes back as it was saved', () => {
    saveRun(run())
    expect(loadRun(NOW).run?.sessionId).toBe('s1')
    expect(loadRun(NOW).run?.completedAt).toBe('2026-12-14T14:01:02')
  })

  it('is ignored when it is not a run this version understands', () => {
    localStorage.setItem(HOME_RUN_KEY, JSON.stringify({ version: 1, run: { sessionId: 1 } }))
    expect(loadRun(NOW)).toEqual({ run: null, dropped: null })
    localStorage.setItem(
      HOME_RUN_KEY,
      JSON.stringify({ version: 1, run: { ...run(), status: 'complete', result: null } }),
    )
    expect(loadRun(NOW).run).toBeNull()
    localStorage.setItem(HOME_RUN_KEY, '{oops')
    expect(loadRun(NOW).run).toBeNull()
  })

  it(`is dropped, and said to be, after ${RESULT_KEEP_DAYS} days`, () => {
    saveRun(run({ completedAt: '2026-12-01T10:00:00' }))
    expect(loadRun(NOW)).toEqual({ run: null, dropped: 'old' })
    expect(localStorage.getItem(HOME_RUN_KEY)).toBeNull()
  })

  it('keeps a run still going however old it looks: the page decides whether it is lost', () => {
    saveRun(
      run({
        status: 'running',
        result: undefined,
        completedAt: undefined,
        startedAt: '2026-12-01T10:00:00',
      }),
    )
    expect(loadRun(NOW).run?.status).toBe('running')
  })

  it('is cleared on request', () => {
    saveRun(run())
    clearRun()
    expect(loadRun(NOW).run).toBeNull()
  })
})

describe('is a running run lost', () => {
  const running = run({ status: 'running', result: undefined, completedAt: undefined })
  it('is not within the hour the server keeps it, and is after', () => {
    expect(runIsLost(running, new Date('2026-12-14T14:30:00'))).toBe(false)
    expect(runIsLost(running, new Date('2026-12-14T15:30:00'))).toBe(true)
    expect(runIsLost(run(), NOW)).toBe(false)
  })
})

describe('describeAge', () => {
  it('says today, yesterday or how many days ago', () => {
    expect(describeAge('2026-12-14T14:01:00', NOW)).toMatch(/^today at /)
    expect(describeAge('2026-12-13T20:00:00', NOW)).toContain('yesterday')
    expect(describeAge('2026-12-13T09:00:00', NOW)).toContain('1 day ago')
    expect(describeAge('2026-12-11T09:00:00', NOW)).toContain('3 days ago')
  })
})

describe('pantryFingerprint', () => {
  it('is the same for the same pantry in any order and changes when anything does', () => {
    const a = [
      { name: 'egg', quantity: 3 },
      { name: 'rice', quantity: 1 },
    ]
    const reordered = [a[1]!, a[0]!]
    expect(pantryFingerprint(a)).toBe(pantryFingerprint(reordered))
    expect(pantryFingerprint(a)).not.toBe(pantryFingerprint([{ name: 'egg', quantity: 2 }, a[1]!]))
    expect(pantryFingerprint(a)).not.toBe(pantryFingerprint([a[0]!]))
  })
})

describe('slimResult', () => {
  it('keeps what the result view reads and drops the rest of the trace', () => {
    const full = {
      recipe_id: 'a',
      final_response: 'x',
      stream_messages: ['one', 'two'],
      processing_trace: [
        { step: 'early', ranking: [{ recipe_id: 'a' }, { recipe_id: 'b' }] },
        { step: 'last', ranking: [{ recipe_id: 'a' }, { recipe_id: 'b' }, { recipe_id: 'c' }] },
      ],
    } as unknown as RecommendationResult

    const slim = slimResult(full)

    expect(slim.final_response).toBe('x')
    expect('stream_messages' in slim).toBe(false)
    expect(slim.processing_trace).toHaveLength(1)
    expect(slim.processing_trace?.[0]?.ranking.map((r) => r.recipe_id)).toEqual(['a'])
    expect(Object.keys(slim.processing_trace?.[0] ?? {})).toEqual(['ranking'])
    expect(JSON.stringify(slim).length).toBeLessThan(JSON.stringify(full).length)
  })

  it('is fine with no trace at all', () => {
    expect(slimResult({ final_response: 'x' } as RecommendationResult)).toEqual({
      final_response: 'x',
    })
  })
})
