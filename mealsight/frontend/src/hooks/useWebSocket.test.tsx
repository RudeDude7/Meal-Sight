import { act } from 'react'
import { createRoot } from 'react-dom/client'
import type { Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { useWebSocket, type UseWebSocketResult } from '@/hooks/useWebSocket'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

class FakeSocket {
  static instances: FakeSocket[] = []
  onopen: (() => void) | null = null
  onmessage: ((event: { data: string }) => void) | null = null
  onerror: (() => void) | null = null
  onclose: (() => void) | null = null
  constructor(public url: string) {
    FakeSocket.instances.push(this)
  }
  close(): void {}
  emit(message: object): void {
    this.onmessage?.({ data: JSON.stringify(message) })
  }
}

let root: Root | undefined
let container: HTMLElement | undefined
const seen: { session: string | null; ws: UseWebSocketResult }[] = []

function Probe({ session }: { session: string | null }) {
  const ws = useWebSocket(session)
  seen.push({ session, ws })
  return null
}

function show(session: string | null): void {
  act(() => root?.render(<Probe session={session} />))
}

beforeEach(() => {
  FakeSocket.instances = []
  seen.length = 0
  vi.stubGlobal('WebSocket', FakeSocket)
  container = document.createElement('div')
  document.body.append(container)
  root = createRoot(container)
})
afterEach(() => {
  act(() => root?.unmount())
  container?.remove()
  vi.unstubAllGlobals()
})

describe('useWebSocket', () => {
  it('never hands the previous run its own error or result', () => {
    show('run-a')
    act(() =>
      FakeSocket.instances[0]?.emit({
        type: 'error',
        session_id: 'run-a',
        message: 'boom',
        code: 'x',
      }),
    )
    expect(seen.at(-1)?.ws.error).toBe('boom')

    // The page starts a new recommendation: no session for a moment, then a new one.
    show(null)
    const before = seen.length
    show('run-b')

    // Every value returned from the first render of the new run on says nothing of the old one. (A page that saw
    // "boom" here moved to "Something went wrong" and stayed there while the new run finished.)
    const after = seen.slice(before)
    expect(after.length).toBeGreaterThan(0)
    expect(after.every((entry) => entry.ws.error === null && entry.ws.result === null)).toBe(true)
  })

  it('does not hand a run its predecessor’s error even when the session changes directly', () => {
    show('run-a')
    act(() =>
      FakeSocket.instances[0]?.emit({
        type: 'error',
        session_id: 'run-a',
        message: 'boom',
        code: 'x',
      }),
    )
    const before = seen.length
    show('run-b') // no idle render in between: the clearing effect has not run for the first render
    expect(seen.slice(before)[0]?.ws.error).toBeNull()
    expect(seen.slice(before).every((entry) => entry.ws.error === null)).toBe(true)
  })

  it('does not hand a finished run result to the run that follows it', () => {
    show('run-a')
    act(() =>
      FakeSocket.instances[0]?.emit({
        type: 'complete',
        session_id: 'run-a',
        result: { final_response: 'old answer' },
      }),
    )
    expect(seen.at(-1)?.ws.result).not.toBeNull()
    show(null)
    expect(seen.at(-1)?.ws.result).toBeNull()
    const before = seen.length
    show('run-b')
    expect(seen.slice(before).every((entry) => entry.ws.result === null)).toBe(true)
  })

  it('still delivers the new run its own messages', () => {
    show('run-a')
    show('run-b')
    act(() =>
      FakeSocket.instances.at(-1)?.emit({
        type: 'complete',
        session_id: 'run-b',
        result: { final_response: 'new answer' },
      }),
    )
    expect(seen.at(-1)?.ws.result).toEqual({ final_response: 'new answer' })
  })
})
