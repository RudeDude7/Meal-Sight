import { act } from 'react'
import { createRoot } from 'react-dom/client'
import type { Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const checkDislikes = vi.fn()
vi.mock('@/api/profile', () => ({
  checkDislikes: (...args: unknown[]) => checkDislikes(...args) as unknown,
}))

const { useDislikedNames } = await import('@/lib/useDislikedNames')

function Probe({ names }: { names: string[] }) {
  const disliked = useDislikedNames(names)
  return <p data-testid="out">{[...disliked].join(',') || 'none'}</p>
}

let root: Root | undefined
let container: HTMLElement | undefined
beforeEach(() => {
  // Braces matter: returning the mock from a beforeEach makes vitest CALL it afterwards, as a cleanup.
  checkDislikes.mockReset()
})
afterEach(() => {
  if (root) act(() => root?.unmount())
  container?.remove()
  root = undefined
  container = undefined
})

async function mount(names: string[]): Promise<string> {
  container = document.createElement('div')
  document.body.appendChild(container)
  root = createRoot(container)
  await act(async () => root?.render(<Probe names={names} />))
  return container.textContent ?? ''
}

describe('useDislikedNames', () => {
  it('returns what the server names', async () => {
    checkDislikes.mockResolvedValue({ disliked: ['cilantro'], note: 'x' })
    expect(await mount(['cilantro', 'basil'])).toBe('cilantro')
  })

  it('swallows a failed request: nothing is marked and nothing is thrown', async () => {
    // A rejection nobody handled is how a swallowed error would escape: collect any that happen.
    const unhandled: unknown[] = []
    const record = (reason: unknown): void => void unhandled.push(reason)
    process.on('unhandledRejection', record)
    try {
      checkDislikes.mockImplementation(() => Promise.reject(new Error('down')))
      expect(await mount(['cilantro'])).toBe('none')
      await new Promise((resolve) => setTimeout(resolve, 20)) // let any stray rejection surface
      expect(checkDislikes).toHaveBeenCalledTimes(1)
      expect(unhandled).toEqual([])
    } finally {
      process.off('unhandledRejection', record)
    }
  })

  it('swallows a request that throws before it starts', async () => {
    checkDislikes.mockImplementation(() => {
      throw new Error('down')
    })
    expect(await mount(['cilantro'])).toBe('none')
  })

  it('asks nothing of the server for an empty list', async () => {
    expect(await mount([])).toBe('none')
    expect(checkDislikes).not.toHaveBeenCalled()
  })
})
