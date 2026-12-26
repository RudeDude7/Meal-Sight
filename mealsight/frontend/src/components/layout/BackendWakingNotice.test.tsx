import { act } from 'react'
import { createRoot } from 'react-dom/client'
import type { Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { BackendWakingNotice } from '@/components/layout/BackendWakingNotice'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let status: { phase: string; secondsWaiting: number; health: unknown } = {
  phase: 'waking',
  secondsWaiting: 5,
  health: null,
}
vi.mock('@/lib/backendStatusContext', () => ({ useBackendStatus: () => status }))

let root: Root | undefined
let container: HTMLElement | undefined
afterEach(() => {
  if (root) act(() => root?.unmount())
  container?.remove()
})

function text(): string {
  container = document.createElement('div')
  document.body.append(container)
  root = createRoot(container)
  act(() => root?.render(<BackendWakingNotice />))
  return container.textContent ?? ''
}

describe('BackendWakingNotice', () => {
  it('says what is known (it is not answering) and offers the idle spin-down as one possible cause, not as fact', () => {
    status = { phase: 'waking', secondsWaiting: 5, health: null }
    const shown = text()
    expect(shown).not.toContain('Nothing is wrong')
    expect(shown).toContain("isn't answering")
    expect(shown).toContain('If it was idle')
    expect(shown).toContain('may have restarted or stopped')
  })

  it('does not claim a long wait is a normal cold start', () => {
    status = { phase: 'waking', secondsWaiting: 200, health: null }
    const shown = text()
    expect(shown).toContain('if it stays down, the demo may need a restart')
    expect(shown).not.toContain('Nothing is wrong')
  })
})
