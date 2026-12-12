import { act } from 'react'
import { createRoot } from 'react-dom/client'
import type { Root } from 'react-dom/client'
import { afterEach, describe, expect, it } from 'vitest'

import { ProcessingTrace } from '@/components/recommend/ProcessingTrace'
import { describeCompletedRun, summarizeRun } from '@/lib/runSummary'
import type { WSMessage } from '@/types/websocket'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const BASE = { version: 1, session_id: 's1' }
const at = (seconds: number): string =>
  new Date(Date.UTC(2026, 11, 12, 12, 0, 0) + seconds * 1000).toISOString()

function run(durationSeconds: number, nodes: string[]): WSMessage[] {
  const messages: WSMessage[] = []
  nodes.forEach((node, i) => {
    messages.push({ ...BASE, type: 'node_start', node, timestamp: at(i) })
    messages.push({
      ...BASE,
      type: 'node_complete',
      node,
      duration_ms: 500,
      timestamp: at(i + 0.5),
    })
  })
  messages.push({ ...BASE, type: 'complete', result: {}, timestamp: at(durationSeconds) })
  return messages
}

const NODES = ['validate_input', 'perceive', 'merge']

let root: Root | undefined
let container: HTMLElement | undefined
function mount(ui: React.ReactElement): void {
  container = document.createElement('div')
  document.body.appendChild(container)
  root = createRoot(container)
  act(() => root?.render(ui))
}
afterEach(() => {
  if (root) act(() => root?.unmount())
  container?.remove()
  root = undefined
  container = undefined
})

const toggle = (): HTMLButtonElement | null =>
  container?.querySelector('button[aria-expanded]') ?? null
const text = (): string => container?.textContent ?? ''

describe('summarizing a run', () => {
  it('reports the backend wall clock and the distinct steps that completed', () => {
    const summary = summarizeRun(run(31.5, NODES))
    expect(summary.seconds).toBeCloseTo(31.5, 3)
    expect(summary.steps).toBe(3)
    expect(describeCompletedRun(summary)).toBe('Completed in 31.5s across 3 steps')
  })

  it('does not invent a duration for an unfinished run', () => {
    const summary = summarizeRun(run(31.5, NODES).slice(0, -1))
    expect(summary.seconds).toBeNull()
    expect(describeCompletedRun(summary)).toBe('Completed across 3 steps')
  })
})

describe('the processing trace', () => {
  it('is expanded mid-run and has nothing to collapse', () => {
    mount(<ProcessingTrace messages={run(10, NODES).slice(0, 4)} running completed={false} />)
    expect(toggle()).toBeNull()
    expect(text()).toContain('Validating input')
    expect(container?.querySelector('.animate-strip-print-in')).not.toBeNull()
  })

  it('collapses to one summary line when the run completes', () => {
    mount(<ProcessingTrace messages={run(31.5, NODES)} running={false} completed />)
    expect(text()).toContain('Completed in 31.5s across 3 steps')
    expect(toggle()?.getAttribute('aria-expanded')).toBe('false')
    expect(text()).not.toContain('Validating input')
  })

  it('opens on click to the same steps, with no entrance animation, and closes again', () => {
    mount(<ProcessingTrace messages={run(31.5, NODES)} running={false} completed />)
    act(() => toggle()?.click())
    expect(toggle()?.getAttribute('aria-expanded')).toBe('true')
    expect(text()).toContain('Validating input')
    expect(text()).toContain('Analyzing what you sent')
    expect(container?.querySelector('.animate-strip-print-in')).toBeNull()
    act(() => toggle()?.click())
    expect(text()).not.toContain('Validating input')
  })

  it('does not remember the choice across runs', () => {
    const first = run(12, NODES)
    mount(<ProcessingTrace key="a" messages={first} running={false} completed />)
    act(() => toggle()?.click())
    expect(text()).toContain('Validating input')
    act(() => root?.render(<ProcessingTrace key="b" messages={first} running={false} completed />))
    expect(toggle()?.getAttribute('aria-expanded')).toBe('false')
  })

  it('stays open for a failed run, because where it stopped is the useful part', () => {
    mount(
      <ProcessingTrace messages={run(5, NODES).slice(0, 4)} running={false} completed={false} />,
    )
    expect(toggle()).toBeNull()
    expect(text()).toContain('Validating input')
  })
})
