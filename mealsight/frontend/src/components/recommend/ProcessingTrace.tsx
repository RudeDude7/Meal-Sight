import { useState } from 'react'

import { Button } from '@/components/primitives/Button'
import { LiveFeed } from '@/components/recommend/LiveFeed'
import { PipelineProgress } from '@/components/recommend/PipelineProgress'
import { describeCompletedRun, summarizeRun } from '@/lib/runSummary'
import type { WSMessage } from '@/types/websocket'

interface ProcessingTraceProps {
  messages: WSMessage[]
  /** True from submission until the run finishes (or fails). */
  running: boolean
  /** True only for a run that ended with a result; a failed run keeps its trace open. */
  completed: boolean
}

const TRACE_ID = 'processing-trace-details'

/**
 * The pipeline view and live feed, which are the centrepiece while a run is in flight and clutter once it is
 * over. While running they are always shown and there is nothing to collapse. When the run completes they
 * fold into one summary line ("Completed in 31.5s across 11 steps"), collapsed by default, and open on
 * click to exactly what was shown during the run.
 *
 * Three rules, all deliberate:
 *  - Never collapsed mid-run: while `running`, the toggle does not exist and the details always render.
 *  - No motion on the transition. The design system permits motion only while something is happening, and
 *    the run is over, so the opened details render their Strips with animateIn off (a settled log must not
 *    replay arrival animations it never had).
 *  - The choice is not remembered. `open` lives in this component's own state only, and Home keys the
 *    component by session, so the next run starts collapsed again.
 * A failed run is not "completed": its trace stays open, because where it stopped is the useful part.
 */
export function ProcessingTrace({ messages, running, completed }: ProcessingTraceProps) {
  const [open, setOpen] = useState(false)

  const collapsible = completed && !running
  const showDetails = !collapsible || open
  const animateIn = running

  return (
    <div>
      {collapsible && (
        <Button
          variant="ghost"
          className="w-full !px-0 text-left"
          aria-expanded={open}
          aria-controls={TRACE_ID}
          onClick={() => setOpen((current) => !current)}
        >
          {describeCompletedRun(summarizeRun(messages))}
          <span className="text-steel-400">{open ? ' · Hide steps' : ' · Show steps'}</span>
        </Button>
      )}
      {showDetails && (
        <div id={TRACE_ID}>
          <div className={collapsible ? 'mt-2' : undefined}>
            <PipelineProgress messages={messages} animateIn={animateIn} />
          </div>
          <div className="mt-4">
            <LiveFeed messages={messages} animateIn={animateIn} />
          </div>
        </div>
      )}
    </div>
  )
}
